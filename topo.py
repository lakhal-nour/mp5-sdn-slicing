#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MP5 - Partie 2 (SDN + 5G) : topologie Mininet.
(La topologie de la partie 1 est conservee dans topo_v1.py.)

                         +-- s2 --+         +-- srv   10.0.0.4
  ran --(goulot)-- s1 ---+        +-- s4 ---+-- upf1  10.0.0.11  (embb)
  10.0.0.1               +-- s3 --+         +-- upf2  10.0.0.12  (urllc)
  (gNB + UE)                                +-- upf3  10.0.0.13  (mmtc)
                                            +-- cp    10.0.0.20  (AMF, SMF, ... + MongoDB)
                                            +-- hbe   10.0.0.30  (trafic de fond)

  Chemin rapide     : s1 - s2 - s4 (2 ms par lien)
  Chemin secondaire : s1 - s3 - s4 (10 ms par lien)
  Goulot            : lien s1 -> ran (s1-eth1), 10 Mbit/s, une file HTB par slice
                      (qos_from_slices.py, d'apres slices.json ; sens descendant)

Utilisation :
  sudo python3 topo.py        -> avec Ryu (lance avant), ouvre l'invite mininet>
  sudo python3 topo.py seul   -> sans controleur : switches "learning" classiques,
                                 lien s1-s3 coupe pour eviter la boucle du losange.
                                 Sert a tester la topologie avant la phase 5.
  sudo python3 topo.py 5g     -> avec Ryu + lance la 5G (Open5GS, UERANSIM), invite mininet>
  sudo python3 topo.py mesure5g avec|sans
                              -> lance la 5G, mesure les slices sous congestion, s'arrete.
                                 "sans" : Ryu lance avec SLICING=0 ; "avec" : SLICING=1.
  sudo python3 topo.py panne5g
                              -> lance la 5G, coupe le lien s1-s2 de t=10 s a t=20 s pendant
                                 un ping du robot (Ryu SLICING=1 doit rerouter par s3).
  sudo python3 topo.py ml5g <etiquette> [nb_journees] [graine]
                              -> partie ML : lance la 5G et joue des "journees" de trafic
                                 (video qui monte et descend), resultats dans ml/runs/.
  Pour la 5G : arreter d'abord les services (sudo systemctl stop 'open5gs-*' mongod).
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import slice_config
from qos_from_slices import port_name

from mininet.cli import CLI
from mininet.link import TCLink
from mininet.log import info, setLogLevel
from mininet.net import Mininet
from mininet.node import OVSKernelSwitch, RemoteController

HERE = os.path.dirname(os.path.abspath(__file__))
SLICES_FILE = os.path.join(HERE, "slices.json")

# nom, IP, switch, port du switch. Dernier octet de la MAC = dernier octet de l'IP.
# Les numeros de port sont fixes : slicing.py en dependra.
HOTES = [
    ("ran",  "10.0.0.1",  1, 1),
    ("srv",  "10.0.0.4",  4, 3),
    ("upf1", "10.0.0.11", 4, 4),
    ("upf2", "10.0.0.12", 4, 5),
    ("upf3", "10.0.0.13", 4, 6),
    ("cp",   "10.0.0.20", 4, 7),
    ("hbe",  "10.0.0.30", 4, 8),
]

# Plages d'adresses des UE -> UPF qui les sert (comme 5g/gen_5g_configs.py)
ROUTES_UE = [("10.45.0.0/16", "10.0.0.11"),
             ("10.46.0.0/16", "10.0.0.12"),
             ("10.47.0.0/16", "10.0.0.13")]


def mac(ip):
    return "00:00:00:00:00:%02x" % int(ip.split(".")[-1])


def build(avec_controleur):
    net = Mininet(controller=None, switch=OVSKernelSwitch, link=TCLink, build=False)
    if avec_controleur:
        net.addController("c0", controller=RemoteController, ip="127.0.0.1", port=6653)
        opts = {"protocols": "OpenFlow13"}
    else:
        opts = {"failMode": "standalone"}   # le switch apprend les MAC tout seul

    sw = {i: net.addSwitch("s%d" % i, dpid="%016x" % i, **opts) for i in (1, 2, 3, 4)}

    for nom, ip, s, port in HOTES:
        h = net.addHost(nom, ip=ip + "/24", mac=mac(ip))
        if nom == "ran":
            net.addLink(h, sw[s], port2=port)       # goulot : limite par les files HTB
        else:
            net.addLink(h, sw[s], port2=port, bw=100)

    net.addLink(sw[1], sw[2], port1=4, port2=1, bw=100, delay="2ms")    # chemin rapide
    net.addLink(sw[2], sw[4], port1=2, port2=1, bw=100, delay="2ms")
    net.addLink(sw[1], sw[3], port1=5, port2=1, bw=100, delay="10ms")   # chemin secondaire
    net.addLink(sw[3], sw[4], port1=2, port2=2, bw=100, delay="10ms")
    return net


def preparer_hotes(net):
    """Reglages reseau des hotes (rien de 5G n'est lance ici : voir phase 7)."""
    for upf in ("upf1", "upf2", "upf3"):
        net.get(upf).cmd("sysctl -qw net.ipv4.ip_forward=1")
    srv = net.get("srv")
    for plage, upf_ip in ROUTES_UE:
        srv.cmd("ip route replace %s via %s" % (plage, upf_ip))
    net.get("cp").cmd("ip link set lo up")    # AMF, SMF, NRF... en 127.0.0.x
    info("*** Hotes prets : ip_forward dans upf1-3, routes UE dans srv, lo dans cp\n")


def services_actifs():
    """Services systemd open5gs/mongod encore actifs (ils genent les copies dans Mininet)."""
    noms = ["mongod"] + ["open5gs-%sd" % nf for nf in
                         ("nrf", "scp", "ausf", "udm", "udr", "pcf", "bsf", "nssf", "amf", "smf", "upf")]
    sortie = subprocess.run(["systemctl", "is-active"] + noms, stdout=subprocess.PIPE,
                            universal_newlines=True).stdout.split()
    return [n for n, etat in zip(noms, sortie) if etat == "active"]


def main():
    cfg = slice_config.load(SLICES_FILE)
    qos_port = port_name(cfg)   # goulot : s1-eth1
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    etiquette = sys.argv[2] if len(sys.argv) > 2 else ""
    avec_controleur = mode != "seul"
    avec_5g = mode in ("5g", "mesure5g", "panne5g", "ml5g")
    if mode == "mesure5g" and etiquette not in ("avec", "sans"):
        sys.exit("Usage : sudo python3 topo.py mesure5g avec|sans")
    if mode == "ml5g" and not etiquette:
        sys.exit("Usage : sudo python3 topo.py ml5g <etiquette> [nb_journees] [graine]")
    if avec_5g and services_actifs():
        sys.exit("Services encore actifs : %s\nLance d'abord : sudo systemctl stop 'open5gs-*' mongod"
                 % ", ".join(services_actifs()))
    cinq_g = None

    net = build(avec_controleur)
    net.build()
    net.start()
    try:
        if avec_controleur:
            info("*** Attente de la connexion des 4 switches au controleur...\n")
            if not net.waitConnected(timeout=20):
                info("\n!!! Les switches ne trouvent pas le controleur sur 127.0.0.1:6653.\n"
                     "!!! Lance d'abord Ryu dans un autre terminal (voir CLAUDE.md).\n")
                return
        else:
            net.configLinkStatus("s1", "s3", "down")
            info("*** Mode seul : pas de controleur, lien s1-s3 coupe (pas de boucle)\n")

        # Files HTB generees depuis slices.json (une par slice)
        subprocess.call([sys.executable, os.path.join(HERE, "qos_from_slices.py"), SLICES_FILE])
        # API REST de Ryu (slices a chaud) : elle modifie les files par OVSDB,
        # ouvert en TCP sur la machine seulement (127.0.0.1)
        subprocess.call("ovs-vsctl set-manager ptcp:6640:127.0.0.1", shell=True)
        preparer_hotes(net)

        info("*** Test de connectivite\n")
        pertes = net.pingAll()
        if pertes > 0:
            info("!!! Connectivite incomplete (%.0f %% de pertes)\n" % pertes)

        if avec_5g:
            import lancer_5g
            cinq_g = lancer_5g.Cinq_G(net, cfg)
            ue_ips = cinq_g.demarrer()
            if mode == "mesure5g":
                lancer_5g.mesurer(net, ue_ips, etiquette, qos_port)
                return
            if mode == "panne5g":
                lancer_5g.panne(net, ue_ips)
                return
            if mode == "ml5g":
                from ml import journee
                nb = int(sys.argv[3]) if len(sys.argv) > 3 else 1
                graine = int(sys.argv[4]) if len(sys.argv) > 4 else 1
                journee.lancer(net, ue_ips, etiquette, nb, graine)
                return
        CLI(net)
    finally:
        if cinq_g is not None:
            cinq_g.arreter()
        subprocess.call("ovs-vsctl --if-exists clear port %s qos" % qos_port, shell=True)
        subprocess.call("ovs-vsctl del-manager", shell=True)
        net.stop()
        subprocess.call("ovs-vsctl --all destroy qos -- --all destroy queue", shell=True)


if __name__ == "__main__":
    setLogLevel("info")
    main()
