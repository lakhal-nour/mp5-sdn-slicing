# -*- coding: utf-8 -*-
"""
MP5 - SDN & 5G Slicing : controleur Ryu.

Pour chaque nouveau flux, le controleur :
  1. le CLASSE (video, IoT ou best-effort) d'apres ses ports ;
  2. choisit son CHEMIN (video par s2, le reste par s3) ;
  3. choisit sa FILE QoS (q0, q1 ou q2) sur le lien vers le serveur ;
  4. INSTALLE les regles OpenFlow dans tous les switches du chemin.

Variable d'environnement SLICING :
  SLICING=1 (defaut) : slicing active.
  SLICING=0          : tout passe par le meme chemin et la meme file
                       (reseau "sans slicing", pour comparer).
"""
import os

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.lib.packet import arp, ether_types, ethernet, ipv4, packet, tcp, udp
from ryu.ofproto import ofproto_v1_3

SLICING = os.environ.get("SLICING", "1") != "0"

# ----------------------------------------------------------------------
# Ce que le controleur sait du reseau (doit correspondre a topo.py)
# ----------------------------------------------------------------------
# Hotes : adresse IP -> adresse MAC, switch de rattachement, port du switch
HOSTS = {
    "10.0.0.1": {"name": "hvid", "mac": "00:00:00:00:00:01", "sw": 1, "port": 1},
    "10.0.0.2": {"name": "hiot", "mac": "00:00:00:00:00:02", "sw": 1, "port": 2},
    "10.0.0.3": {"name": "hbe",  "mac": "00:00:00:00:00:03", "sw": 1, "port": 3},
    "10.0.0.4": {"name": "srv",  "mac": "00:00:00:00:00:04", "sw": 4, "port": 3},
}

# Liens entre switches : (switch, voisin) -> port de sortie
LINKS = {
    (1, 2): 4, (1, 3): 5,
    (2, 1): 1, (2, 4): 2,
    (3, 1): 1, (3, 4): 2,
    (4, 2): 1, (4, 3): 2,
}

# Slices : switch intermediaire du chemin et numero de file QoS
SLICES = {
    "VIDEO": {"via": 2, "queue": 0},   # chemin rapide    s1-s2-s4
    "IOT":   {"via": 3, "queue": 1},   # chemin secondaire s1-s3-s4
    "BE":    {"via": 3, "queue": 2},   # chemin secondaire s1-s3-s4
}

# Regles de classification : port TCP/UDP -> slice
PORT_VIDEO = 5004
PORT_IOT = 1883

QOS_SWITCH = 4        # le switch qui porte les files...
QOS_PORT = 3          # ...sur son port 3 (lien s4 -> serveur)
DEFAULT_VIA = 2       # chemin unique utilise quand le slicing est desactive
IDLE_TIMEOUT = 30     # une regle inutilisee pendant 30 s est supprimee


class SlicingController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(SlicingController, self).__init__(*args, **kwargs)
        self.datapaths = {}    # numero de switch -> connexion OpenFlow
        self.known_flows = set()
        self.logger.info("=== Controleur MP5 demarre, slicing %s ===",
                         "ACTIVE" if SLICING else "DESACTIVE")

    # ------------------------------------------------------------------
    # 1. Un switch se connecte : on lui donne la regle par defaut
    # ------------------------------------------------------------------
    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def on_switch_connected(self, ev):
        dp = ev.msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        self.datapaths[dp.id] = dp
        # Regle "table-miss" : tout paquet inconnu est envoye au controleur
        actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
        self.add_flow(dp, 0, parser.OFPMatch(), actions)
        self.logger.info("Switch s%d connecte", dp.id)

    def add_flow(self, dp, priority, match, actions, idle_timeout=0):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        dp.send_msg(parser.OFPFlowMod(datapath=dp, priority=priority, match=match,
                                      instructions=inst, idle_timeout=idle_timeout))

    # ------------------------------------------------------------------
    # 2. Un paquet inconnu arrive (packet-in)
    # ------------------------------------------------------------------
    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def on_packet_in(self, ev):
        msg = ev.msg
        dp = msg.datapath
        in_port = msg.match["in_port"]
        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        if eth is None:
            return

        if eth.ethertype == ether_types.ETH_TYPE_ARP:
            self.handle_arp(dp, in_port, pkt)
            return

        ip = pkt.get_protocol(ipv4.ipv4)
        if ip is None or ip.src not in HOSTS or ip.dst not in HOSTS:
            return      # IPv6, LLDP, adresses inconnues : on ignore

        self.handle_ipv4(dp, msg, ip, pkt)

    # ------------------------------------------------------------------
    # ARP : le controleur repond lui-meme (proxy ARP).
    # La topologie contient une boucle : diffuser les requetes ARP
    # provoquerait une tempete de diffusion.
    # ------------------------------------------------------------------
    def handle_arp(self, dp, in_port, pkt):
        req = pkt.get_protocol(arp.arp)
        if req is None or req.opcode != arp.ARP_REQUEST or req.dst_ip not in HOSTS:
            return
        ofp, parser = dp.ofproto, dp.ofproto_parser
        mac = HOSTS[req.dst_ip]["mac"]
        rep = packet.Packet()
        rep.add_protocol(ethernet.ethernet(ethertype=ether_types.ETH_TYPE_ARP,
                                           dst=req.src_mac, src=mac))
        rep.add_protocol(arp.arp(opcode=arp.ARP_REPLY,
                                 src_mac=mac, src_ip=req.dst_ip,
                                 dst_mac=req.src_mac, dst_ip=req.src_ip))
        rep.serialize()
        dp.send_msg(parser.OFPPacketOut(
            datapath=dp, buffer_id=ofp.OFP_NO_BUFFER, in_port=ofp.OFPP_CONTROLLER,
            actions=[parser.OFPActionOutput(in_port)], data=rep.data))

    # ------------------------------------------------------------------
    # Classification : quel type de trafic ?
    # ------------------------------------------------------------------
    @staticmethod
    def classify(l4):
        """l4 = en-tete TCP ou UDP du paquet (ou None). Retourne le nom de la slice."""
        if l4 is not None:
            ports = (l4.src_port, l4.dst_port)
            if PORT_VIDEO in ports:
                return "VIDEO"
            if PORT_IOT in ports:
                return "IOT"
        return "BE"

    # ------------------------------------------------------------------
    # Routage : liste des switches traverses
    # ------------------------------------------------------------------
    @staticmethod
    def compute_path(src_sw, dst_sw, slice_name):
        if src_sw == dst_sw:
            return [src_sw]
        via = SLICES[slice_name]["via"] if SLICING else DEFAULT_VIA
        return [src_sw, via, dst_sw]

    # ------------------------------------------------------------------
    # Flux IPv4 : classer, choisir chemin et file, installer les regles
    # ------------------------------------------------------------------
    def handle_ipv4(self, dp, msg, ip, pkt):
        t = pkt.get_protocol(tcp.tcp)
        u = pkt.get_protocol(udp.udp)
        l4 = t or u

        slice_name = self.classify(l4)
        queue = SLICES[slice_name]["queue"]
        src, dst = HOSTS[ip.src], HOSTS[ip.dst]
        path = self.compute_path(src["sw"], dst["sw"], slice_name)

        # Champs qui identifient le flux (le "5-tuple")
        fields = dict(eth_type=ether_types.ETH_TYPE_IP,
                      ipv4_src=ip.src, ipv4_dst=ip.dst, ip_proto=ip.proto)
        if t is not None:
            fields.update(tcp_src=t.src_port, tcp_dst=t.dst_port)
        elif u is not None:
            fields.update(udp_src=u.src_port, udp_dst=u.dst_port)

        # Journal : une ligne par nouveau flux
        key = tuple(sorted(fields.items()))
        if key not in self.known_flows:
            self.known_flows.add(key)
            self.logger.info(
                "Flux %s -> %s proto %d ports %s => slice %s, chemin %s, file q%d",
                ip.src, ip.dst, ip.proto,
                "%d->%d" % (l4.src_port, l4.dst_port) if l4 is not None else "-",
                slice_name if SLICING else "AUCUNE (slicing desactive)",
                "-".join("s%d" % s for s in path),
                queue if SLICING else 0)

        # Installer une regle dans chaque switch du chemin
        out_port_here = None
        for i, sw in enumerate(path):
            is_last = (i == len(path) - 1)
            out_port = dst["port"] if is_last else LINKS[(sw, path[i + 1])]
            if sw == dp.id:
                out_port_here = out_port
            sw_dp = self.datapaths.get(sw)
            if sw_dp is None:
                self.logger.warning("Switch s%d non connecte, regle non installee", sw)
                continue
            parser = sw_dp.ofproto_parser
            actions = []
            if SLICING and sw == QOS_SWITCH and out_port == QOS_PORT:
                actions.append(parser.OFPActionSetQueue(queue))
            actions.append(parser.OFPActionOutput(out_port))
            self.add_flow(sw_dp, 10, parser.OFPMatch(**fields), actions,
                          idle_timeout=IDLE_TIMEOUT)

        # Renvoyer le premier paquet dans le reseau pour qu'il ne soit pas perdu
        if out_port_here is None:
            return
        ofp, parser = dp.ofproto, dp.ofproto_parser
        actions = []
        if SLICING and dp.id == QOS_SWITCH and out_port_here == QOS_PORT:
            actions.append(parser.OFPActionSetQueue(queue))
        actions.append(parser.OFPActionOutput(out_port_here))
        dp.send_msg(parser.OFPPacketOut(
            datapath=dp, buffer_id=ofp.OFP_NO_BUFFER,
            in_port=msg.match["in_port"], actions=actions, data=msg.data))
