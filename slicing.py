# -*- coding: utf-8 -*-
"""
MP5 - SDN & 5G Slicing : controleur Ryu.

Tout est decrit dans le fichier de slices (SLICES_FILE, par defaut slices.json) :
hotes, goulot, chemins, slices (criteres, file QoS, debits).
  - partie 2 (5G) : slices.json    + topo.py
  - partie 1      : slices_v1.json + topo_v1.py
Pour chaque nouveau flux, le controleur :
  1. le CLASSE dans une slice : par IP (UPF, cp, plage des UE), sinon par port ;
  2. choisit son CHEMIN (celui de la slice) ;
  3. choisit sa FILE QoS sur le lien goulot ;
  4. INSTALLE les regles OpenFlow dans tous les switches du chemin.
Les IP des UE (10.45/16...) sont envoyees vers l'UPF qui sert leur plage.

Variable d'environnement SLICING :
  SLICING=1 (defaut) : slicing active.
  SLICING=0          : tout passe par le meme chemin et la meme file
                       (reseau "sans slicing", pour comparer).

API REST (port 8080 de la VM, Ryu lance avec --network host) : gerer les slices a chaud.
  GET    /slices          -> liste des slices, capacite, somme des minimums
  GET    /slices/<id>     -> une slice
  PUT    /slices/<id>     -> modifier min_mbps, max_mbps, path, description
                             ex. curl -X PUT -d '{"min_mbps": 4}' localhost:8080/slices/embb
  DELETE /slices/<id>     -> supprimer (son trafic passe en best-effort)
Chaque demande repasse le controle d'admission (somme des minimums <= capacite) :
refusee, rien ne change. Les debits sont changes dans la file HTB existante
(OVSDB, ovsdb_queues.py) : le flux n'est pas coupe. Un changement de chemin
efface les regles des flux, qui sont reinstallees au paquet suivant.
Les changements ne sont pas ecrits dans le fichier de slices.

Tableau de bord : http://127.0.0.1:8080/ (dashboard.html). Chaque seconde, Ryu demande a s1
les compteurs des files du goulot (OpenFlow "queue stats") et en tire le debit de chaque
slice (queue_stats.py). GET /stats renvoie ces debits (2 dernieres minutes), l'etat des
liens, les slices et le journal des evenements (API, refus, pannes).
"""
import collections
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)    # pour que "import slice_config" marche sous ryu-manager

import ovsdb_queues
import queue_stats
import slice_config
from qos_from_slices import bits, port_name
from ryu import cfg as ryu_cfg
from ryu.app.wsgi import ControllerBase, Response, WSGIApplication, route
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.lib import hub
from ryu.lib.packet import arp, ether_types, ethernet, ipv4, packet, tcp, udp
from ryu.ofproto import ofproto_v1_3

SLICING = os.environ.get("SLICING", "1") != "0"
CONFIG_FILE = os.environ.get("SLICES_FILE", os.path.join(HERE, "slices.json"))
# Base de configuration d'OVS (ouverte par topo.py : ovs-vsctl set-manager ptcp:6640:127.0.0.1)
_h, _p = os.environ.get("OVSDB_ADDR", "127.0.0.1:6640").rsplit(":", 1)
OVSDB_ADDR = (_h, int(_p))

# ----------------------------------------------------------------------
# Liens entre switches (losange identique dans les deux parties).
# Les hotes et le goulot sont lus dans le fichier de slices.
# ----------------------------------------------------------------------
# Liens entre switches : (switch, voisin) -> port de sortie
LINKS = {
    (1, 2): 4, (1, 3): 5,
    (2, 1): 1, (2, 4): 2,
    (3, 1): 1, (3, 4): 2,
    (4, 2): 1, (4, 3): 2,
}

PORT_LINK = slice_config.port_links(LINKS)   # (switch, port) -> lien

DEFAULT_VIA = 2       # chemin unique utilise quand le slicing est desactive
IDLE_TIMEOUT = 30     # une regle inutilisee pendant 30 s est supprimee
COOKIE = 0x5d1c       # marque les regles des flux (pour les effacer apres une panne)
STATS_PERIOD = 1.0    # tableau de bord : compteurs des files demandes chaque seconde
HISTORY = 120         # points gardes (2 minutes)
DASHBOARD = os.path.join(HERE, "dashboard.html")


class SlicingController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {"wsgi": WSGIApplication}

    def __init__(self, *args, **kwargs):
        super(SlicingController, self).__init__(*args, **kwargs)
        self.datapaths = {}    # numero de switch -> connexion OpenFlow
        self.known_flows = set()
        self.down_links = set()  # liens en panne : frozenset({switch, switch})
        self.slice_paths = {}    # tableau de bord : slice -> dernier chemin installe dans le losange
        # Lecture et validation des slices (controle d'admission compris) :
        # si le fichier est refuse, le controleur ne demarre pas.
        try:
            self.cfg = slice_config.load(CONFIG_FILE)
        except slice_config.ConfigError as e:
            self.logger.error("=== Configuration REFUSEE (%s) : %s ===", CONFIG_FILE, e)
            self.logger.error("=== Controleur arrete : aucune slice n'est installee ===")
            sys.stderr.flush()
            os._exit(1)
        self.hosts = slice_config.hosts_by_ip(self.cfg)
        self.ue_routes = slice_config.ue_routes(self.cfg)   # gardees meme si une slice est supprimee
        self.ovsdb = ovsdb_queues.Ovsdb(OVSDB_ADDR)
        # Tableau de bord : noms des files au demarrage (une slice supprimee garde sa file)
        self.queue_names = {s["queue"]: s["id"] for s in self.cfg["slices"]}
        self.rates = queue_stats.QueueRates()
        # Demande AVANT le goulot : octets recus par s4 depuis l'hote de chaque slice (upf1 pour embb)
        self.entry_ports = slice_config.entry_ports(self.cfg)
        self.entry_rates = queue_stats.QueueRates()
        self.demand, self.demand_t = {}, 0.0
        self.history = collections.deque(maxlen=HISTORY)
        self.journal = collections.deque(maxlen=30)   # (pas "events" : nom deja utilise par Ryu)
        kwargs["wsgi"].register(SliceApi, {"ctrl": self})
        hub.spawn(self.poll_stats)
        self.qos_sw, self.qos_port = slice_config.bottleneck(self.cfg)
        self.logger.info("=== Controleur MP5 demarre, slicing %s ===",
                         "ACTIVE" if SLICING else "DESACTIVE")
        for s in self.cfg["slices"]:
            self.logger.info("Slice chargee : %-12s chemin %-9s file q%d  min %s max %s Mbit/s",
                             s["id"], s["path"], s["queue"], s["min_mbps"], s["max_mbps"])
        self.logger.info("Fichier %s : %d hotes, files sur s%d port %d",
                         CONFIG_FILE, len(self.hosts), self.qos_sw, self.qos_port)
        self.logger.info("API REST : http://127.0.0.1:%d/slices", ryu_cfg.CONF.wsapi_port)

    # ------------------------------------------------------------------
    # 1. Un switch se connecte : on lui donne la regle par defaut
    # ------------------------------------------------------------------
    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def on_switch_connected(self, ev):
        dp = ev.msg.datapath
        ofp, parser = dp.ofproto, dp.ofproto_parser
        self.datapaths[dp.id] = dp
        actions = [parser.OFPActionOutput(ofp.OFPP_CONTROLLER, ofp.OFPCML_NO_BUFFER)]
        self.add_flow(dp, 0, parser.OFPMatch(), actions)
        self.logger.info("Switch s%d connecte", dp.id)

    def add_flow(self, dp, priority, match, actions, idle_timeout=0, cookie=0):
        ofp, parser = dp.ofproto, dp.ofproto_parser
        inst = [parser.OFPInstructionActions(ofp.OFPIT_APPLY_ACTIONS, actions)]
        dp.send_msg(parser.OFPFlowMod(datapath=dp, priority=priority, match=match,
                                      instructions=inst, idle_timeout=idle_timeout,
                                      cookie=cookie))

    # ------------------------------------------------------------------
    # Pannes : un port entre switches tombe ou revient
    # ------------------------------------------------------------------
    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def on_port_status(self, ev):
        msg = ev.msg
        dp, ofp, port = msg.datapath, msg.datapath.ofproto, msg.desc
        link = PORT_LINK.get((dp.id, port.port_no))
        if link is None:
            return          # port vers un hote : on ignore
        down = (msg.reason == ofp.OFPPR_DELETE or bool(port.state & ofp.OFPPS_LINK_DOWN)
                or bool(port.config & ofp.OFPPC_PORT_DOWN))
        if down == (link in self.down_links):
            return          # deja connu (chaque bout du lien previent)
        a, b = sorted(link)
        if down:
            self.down_links.add(link)
            self.logger.warning("!!! Lien s%d-s%d EN PANNE : les flux qui l'utilisent sont reroutes", a, b)
            self.event("panne", "Lien s%d-s%d en panne : flux reroutes" % (a, b))
        else:
            self.down_links.discard(link)
            self.logger.warning("*** Lien s%d-s%d RETABLI : retour aux chemins normaux", a, b)
            self.event("retour", "Lien s%d-s%d retabli : retour aux chemins normaux" % (a, b))
        self.flush_flows()

    def flush_flows(self):
        """Efface les regles des flux (pas la regle par defaut) dans tous les switches :
        les paquets suivants reviennent au controleur, qui recalcule les chemins."""
        for dp in self.datapaths.values():
            ofp, parser = dp.ofproto, dp.ofproto_parser
            dp.send_msg(parser.OFPFlowMod(
                datapath=dp, command=ofp.OFPFC_DELETE, table_id=ofp.OFPTT_ALL,
                cookie=COOKIE, cookie_mask=0xffffffffffffffff,
                out_port=ofp.OFPP_ANY, out_group=ofp.OFPG_ANY, match=parser.OFPMatch()))
        self.known_flows.clear()     # pour journaliser les nouveaux chemins
        self.slice_paths.clear()     # les chemins seront recalcules au paquet suivant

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
        if ip is None:
            return      # IPv6, LLDP : on ignore
        src = slice_config.locate(self.cfg, ip.src, self.ue_routes)
        dst = slice_config.locate(self.cfg, ip.dst, self.ue_routes)
        if src is None or dst is None:
            return      # adresse ni hote ni UE d'une slice : on ignore

        self.handle_ipv4(dp, msg, ip, pkt, src, dst)

    # ------------------------------------------------------------------
    # ARP : le controleur repond lui-meme (proxy ARP).
    # ------------------------------------------------------------------
    def handle_arp(self, dp, in_port, pkt):
        req = pkt.get_protocol(arp.arp)
        if req is None or req.opcode != arp.ARP_REQUEST or req.dst_ip not in self.hosts:
            return
        ofp, parser = dp.ofproto, dp.ofproto_parser
        mac = self.hosts[req.dst_ip]["mac"]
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
    # Classification et routage : deleguees a slice_config (donnees du fichier)
    # ------------------------------------------------------------------
    def classify(self, ip, l4):
        """ip = en-tete IPv4, l4 = en-tete TCP ou UDP (ou None).
        Retourne la slice (un dict du fichier)."""
        ports = (l4.src_port, l4.dst_port) if l4 is not None else ()
        return slice_config.classify_packet(self.cfg, ip.src, ip.dst, ports)

    def compute_path(self, src_sw, dst_sw, sl):
        """Chemin du flux, en evitant les liens en panne. Retourne (chemin, repli)."""
        if src_sw == dst_sw:
            return [src_sw], False
        if not SLICING:
            via = [DEFAULT_VIA] + [v for v in (2, 3) if v != DEFAULT_VIA]
            candidates = [[src_sw, v, dst_sw] for v in via]
        else:
            candidates = slice_config.candidate_paths(self.cfg, sl, src_sw, dst_sw)
            if not candidates:
                self.logger.warning("Chemin de la slice %s incompatible avec s%d -> s%d, "
                                    "chemin par defaut utilise", sl["id"], src_sw, dst_sw)
                candidates = [[src_sw, DEFAULT_VIA, dst_sw]]
        path, repli = slice_config.choose_path(candidates, self.down_links)
        if path is None:
            self.logger.warning("Aucun chemin disponible s%d -> s%d (tous les liens en panne)",
                                src_sw, dst_sw)
        return path, repli

    # ------------------------------------------------------------------
    # Flux IPv4 : classer, choisir chemin et file, installer les regles
    # ------------------------------------------------------------------
    def handle_ipv4(self, dp, msg, ip, pkt, src, dst):
        """src, dst : hotes d'ou vient et ou va le paquet (l'UPF pour une IP d'UE)."""
        t = pkt.get_protocol(tcp.tcp)
        u = pkt.get_protocol(udp.udp)
        l4 = t or u

        sl = self.classify(ip, l4)
        slice_name = sl["id"]
        queue = sl["queue"]
        path, repli = self.compute_path(src["sw"], dst["sw"], sl)
        if path is None:
            return          # pas de chemin : le paquet est perdu
        if len(path) > 1:   # flux qui traverse le losange (pas un flux local a s4)
            ordre = path if path[0] < path[-1] else path[::-1]     # toujours ecrit depuis s1
            self.slice_paths[slice_name] = {"path": "-".join("s%d" % n for n in ordre),
                                            "backup": repli, "t": round(time.time(), 3)}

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
                "Flux %s -> %s proto %d ports %s => slice %s, chemin %s%s, file q%d",
                ip.src, ip.dst, ip.proto,
                "%d->%d" % (l4.src_port, l4.dst_port) if l4 is not None else "-",
                slice_name if SLICING else "AUCUNE (slicing desactive)",
                "-".join("s%d" % s for s in path),
                " (SECOURS, panne)" if repli else "",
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
            if SLICING and sw == self.qos_sw and out_port == self.qos_port:
                actions.append(parser.OFPActionSetQueue(queue))
            actions.append(parser.OFPActionOutput(out_port))
            self.add_flow(sw_dp, 10, parser.OFPMatch(**fields), actions,
                          idle_timeout=IDLE_TIMEOUT, cookie=COOKIE)

        # Renvoyer le premier paquet dans le reseau pour qu'il ne soit pas perdu
        if out_port_here is None:
            return
        ofp, parser = dp.ofproto, dp.ofproto_parser
        actions = []
        if SLICING and dp.id == self.qos_sw and out_port_here == self.qos_port:
            actions.append(parser.OFPActionSetQueue(queue))
        actions.append(parser.OFPActionOutput(out_port_here))
        dp.send_msg(parser.OFPPacketOut(
            datapath=dp, buffer_id=ofp.OFP_NO_BUFFER,
            in_port=msg.match["in_port"], actions=actions, data=msg.data))

    # ------------------------------------------------------------------
    # API REST : modifier / supprimer une slice a chaud
    # Chaque methode renvoie (code HTTP, reponse JSON).
    # ------------------------------------------------------------------
    def api_state(self):
        return {"slicing": SLICING,
                "capacity_mbps": self.cfg["link_capacity_mbps"],
                "total_min_mbps": slice_config.total_min(self.cfg),
                "paths": sorted(self.cfg["paths"]),
                "slices": self.cfg["slices"]}

    def api_update(self, sid, changes):
        if not SLICING:
            return 409, {"error": "slicing desactive (SLICING=0) : rien a modifier"}
        old = slice_config.find_slice(self.cfg, sid)
        try:
            new_cfg = slice_config.update_slice(self.cfg, sid, changes)
        except KeyError:
            return 404, {"error": "slice inconnue : %s" % sid}
        except slice_config.ConfigError as e:
            self.logger.warning("API : modification de %s REFUSEE : %s", sid, e)
            demande = ", ".join("%s %s" % (k.replace("_mbps", ""), v) for k, v in changes.items()) \
                if isinstance(changes, dict) else str(changes)
            self.event("refus", "%s (%s) refusee : %s" % (sid, demande, e))
            return 400, {"error": "refuse : %s" % e}
        new = slice_config.find_slice(new_cfg, sid)
        # 1. Debits : modifier la file HTB existante (pas de coupure)
        if (new["min_mbps"], new["max_mbps"]) != (old["min_mbps"], old["max_mbps"]):
            try:
                self.ovsdb.set_queue_rates(port_name(self.cfg), new["queue"],
                                           bits(new["min_mbps"]), bits(new["max_mbps"]))
            except ovsdb_queues.OvsdbError as e:
                self.logger.error("API : file q%d non modifiee : %s", new["queue"], e)
                self.event("refus", "%s : file q%d non modifiee (%s)" % (sid, new["queue"], e))
                return 503, {"error": "file non modifiee : %s" % e}
        self.cfg = new_cfg
        self.logger.warning("API : slice %s modifiee : min %s -> %s, max %s -> %s Mbit/s, "
                            "chemin %s -> %s (somme des minimums %s / %s)",
                            sid, old["min_mbps"], new["min_mbps"], old["max_mbps"],
                            new["max_mbps"], old["path"], new["path"],
                            slice_config.total_min(new_cfg), new_cfg["link_capacity_mbps"])
        self.event("api", "%s : min %s -> %s, max %s -> %s Mbit/s%s" % (
            sid, old["min_mbps"], new["min_mbps"], old["max_mbps"], new["max_mbps"],
            ", chemin %s -> %s" % (old["path"], new["path"]) if new["path"] != old["path"] else ""))
        # 2. Chemin : effacer les regles, les flux sont reclasses au paquet suivant
        if new["path"] != old["path"]:
            self.flush_flows()
        return 200, new

    def api_delete(self, sid):
        if not SLICING:
            return 409, {"error": "slicing desactive (SLICING=0) : rien a supprimer"}
        try:
            new_cfg = slice_config.delete_slice(self.cfg, sid)
        except KeyError:
            return 404, {"error": "slice inconnue : %s" % sid}
        except slice_config.ConfigError as e:
            self.event("refus", "suppression de %s refusee : %s" % (sid, e))
            return 400, {"error": "refuse : %s" % e}
        self.cfg = new_cfg
        self.event("api", "%s supprimee : son trafic passe en %s"
                   % (sid, slice_config.default_slice(new_cfg)["id"]))
        self.logger.warning("API : slice %s SUPPRIMEE, son trafic passe en %s",
                            sid, slice_config.default_slice(new_cfg)["id"])
        self.flush_flows()      # les flux de la slice sont reclasses (best-effort)
        return 200, {"deleted": sid}

    # ------------------------------------------------------------------
    # Tableau de bord : statistiques des files, journal d'evenements
    # ------------------------------------------------------------------
    def event(self, kind, text):
        """kind : api, refus, panne, retour (couleur dans le tableau de bord)."""
        self.journal.append({"t": round(time.time(), 3), "kind": kind, "text": text})

    def poll_stats(self):
        """Chaque seconde : compteurs des files du goulot (s1) et des ports d'entree (s4)."""
        while True:
            dp = self.datapaths.get(self.qos_sw)
            if dp is not None:
                ofp, parser = dp.ofproto, dp.ofproto_parser
                dp.send_msg(parser.OFPQueueStatsRequest(dp, 0, self.qos_port, ofp.OFPQ_ALL))
            for sw in sorted({sw for sw, _ in self.entry_ports.values()}):
                dp = self.datapaths.get(sw)
                if dp is not None:
                    dp.send_msg(dp.ofproto_parser.OFPPortStatsRequest(dp, 0, dp.ofproto.OFPP_ANY))
            hub.sleep(STATS_PERIOD)

    @set_ev_cls(ofp_event.EventOFPQueueStatsReply, MAIN_DISPATCHER)
    def on_queue_stats(self, ev):
        counters = {st.queue_id: (st.tx_bytes, st.tx_errors)
                    for st in ev.msg.body if st.port_no == self.qos_port}
        point = self.rates.update(counters, time.time())
        if point is not None:
            # demande avant le goulot, si la mesure de s4 est recente (sinon absente du point)
            if self.demand and point["t"] - self.demand_t < 2 * STATS_PERIOD:
                point["demand"] = dict(self.demand)
            self.history.append(point)

    @set_ev_cls(ofp_event.EventOFPPortStatsReply, MAIN_DISPATCHER)
    def on_port_stats(self, ev):
        ports = {st.port_no: st for st in ev.msg.body}
        counters = {q: (ports[port].rx_bytes, ports[port].rx_dropped)
                    for q, (sw, port) in self.entry_ports.items()
                    if sw == ev.msg.datapath.id and port in ports}
        point = self.entry_rates.update(counters, time.time())
        if point is not None:
            self.demand, self.demand_t = point["mbps"], point["t"]

    def api_stats(self):
        links = sorted({tuple(sorted(l)) for l in PORT_LINK.values()})
        return {"t": round(time.time(), 3),
                "slicing": SLICING,
                "capacity_mbps": self.cfg["link_capacity_mbps"],
                "total_min_mbps": slice_config.total_min(self.cfg),
                "bottleneck": port_name(self.cfg),
                "switches": sorted(self.datapaths),
                "paths": {k: "-".join(v) for k, v in sorted(self.cfg["paths"].items())},
                "queues": [{"queue": q, "name": n} for q, n in sorted(self.queue_names.items())],
                "slices": self.cfg["slices"],
                "links": [{"name": "s%d-s%d" % l, "up": frozenset(l) not in self.down_links}
                          for l in links],
                "history": list(self.history),
                "slice_paths": self.slice_paths,
                "events": list(self.journal)}


def _json(code, body):
    return Response(status=code, content_type="application/json", charset="utf-8",
                    body=(json.dumps(body, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


class SliceApi(ControllerBase):
    """Routes HTTP de l'API ; le travail est fait par le controleur."""

    def __init__(self, req, link, data, **config):
        super(SliceApi, self).__init__(req, link, data, **config)
        self.ctrl = data["ctrl"]

    @route("dashboard", "/", methods=["GET"])
    def dashboard(self, req, **kwargs):
        with open(DASHBOARD, "rb") as f:        # relu a chaque fois : modifiable sans relancer Ryu
            return Response(status=200, content_type="text/html", charset="utf-8", body=f.read())

    @route("dashboard", "/stats", methods=["GET"])
    def stats(self, req, **kwargs):
        return _json(200, self.ctrl.api_stats())

    @route("slices", "/slices", methods=["GET"])
    def list_slices(self, req, **kwargs):
        return _json(200, self.ctrl.api_state())

    @route("slices", "/slices/{sid}", methods=["GET"])
    def get_slice(self, req, sid, **kwargs):
        sl = slice_config.find_slice(self.ctrl.cfg, sid)
        return _json(200, sl) if sl else _json(404, {"error": "slice inconnue : %s" % sid})

    @route("slices", "/slices/{sid}", methods=["PUT"])
    def put_slice(self, req, sid, **kwargs):
        try:
            changes = json.loads(req.body.decode("utf-8") or "{}")
        except ValueError:
            return _json(400, {"error": "corps JSON invalide"})
        return _json(*self.ctrl.api_update(sid, changes))

    @route("slices", "/slices/{sid}", methods=["DELETE"])
    def delete_slice(self, req, sid, **kwargs):
        return _json(*self.ctrl.api_delete(sid))
