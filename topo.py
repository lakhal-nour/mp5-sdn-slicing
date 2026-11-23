#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MP5 - SDN & 5G Slicing : topologie Mininet.

  hvid --+                +-- s2 --+
  hiot --+-- s1 (entree) -+        +-- s4 (sortie) -- srv
  hbe  --+                +-- s3 --+

  Chemin rapide     : s1 - s2 - s4 (2 ms par lien)
  Chemin secondaire : s1 - s3 - s4 (10 ms par lien)
  Goulot            : lien s4 -> srv, 10 Mbit/s, avec 3 files QoS (qos.sh)

Utilisation :
  sudo python3 topo.py              -> ouvre l'invite Mininet (mininet>)
  sudo python3 topo.py test         -> lance le scenario de test automatique
  sudo python3 topo.py test avec    -> idem, et etiquette le resultat "avec"
"""
import json
import os
import subprocess
import sys
import time

from mininet.cli import CLI
from mininet.link import TCLink
from mininet.log import info, setLogLevel
from mininet.net import Mininet
from mininet.node import OVSKernelSwitch, RemoteController

HERE = os.path.dirname(os.path.abspath(__file__))
DUREE = 15  # duree du test en secondes

# nom, hote, port, options iperf3, debit demande (texte)
FLUX = [
    ("Video",       "hvid", 5004, "-u -b 6M",           "6 Mbit/s"),
    ("IoT",         "hiot", 1883, "-u -b 500K -l 100",  "0.5 Mbit/s"),
    ("Best-effort", "hbe",  5201, "-u -b 20M",          "20 Mbit/s"),
]


def build():
    net = Mininet(controller=None, switch=OVSKernelSwitch, link=TCLink, build=False)
    net.addController("c0", controller=RemoteController, ip="127.0.0.1", port=6653)

    hvid = net.addHost("hvid", ip="10.0.0.1/24", mac="00:00:00:00:00:01")
    hiot = net.addHost("hiot", ip="10.0.0.2/24", mac="00:00:00:00:00:02")
    hbe = net.addHost("hbe", ip="10.0.0.3/24", mac="00:00:00:00:00:03")
    srv = net.addHost("srv", ip="10.0.0.4/24", mac="00:00:00:00:00:04")

    s1, s2, s3, s4 = [net.addSwitch("s%d" % i, dpid="%016x" % i, protocols="OpenFlow13")
                      for i in (1, 2, 3, 4)]

    # Les numeros de port sont fixes : slicing.py en depend.
    net.addLink(hvid, s1, port2=1, bw=100)
    net.addLink(hiot, s1, port2=2, bw=100)
    net.addLink(hbe, s1, port2=3, bw=100)
    net.addLink(s1, s2, port1=4, port2=1, bw=100, delay="2ms")     # chemin rapide
    net.addLink(s2, s4, port1=2, port2=1, bw=100, delay="2ms")
    net.addLink(s1, s3, port1=5, port2=1, bw=100, delay="10ms")    # chemin secondaire
    net.addLink(s3, s4, port1=2, port2=2, bw=100, delay="10ms")
    net.addLink(s4, srv, port1=3)   # goulot : limite a 10 Mbit/s par qos.sh
    return net


def lire_resultat(fichier):
    """Lit le rapport JSON du serveur iperf3. Retourne (debit Mbit/s, gigue ms, pertes %)."""
    try:
        with open(fichier) as f:
            rapport = json.load(f)
        fin = rapport["end"]
        s = fin.get("sum_received") or fin["sum"]
        # Debit recu : on additionne les octets recus a chaque intervalle.
        # (Selon la version d'iperf3, le total "sum" du serveur vaut 0 en UDP.)
        octets = sum(i["sum"]["bytes"] for i in rapport.get("intervals", []))
        duree = sum(i["sum"]["seconds"] for i in rapport.get("intervals", []))
        if octets > 0 and duree > 0:
            debit = octets * 8 / duree / 1e6
        else:
            debit = s.get("bits_per_second", 0) / 1e6
        return debit, s.get("jitter_ms", 0), s.get("lost_percent", 0)
    except Exception:
        return None


def scenario(net, etiquette, ping_pertes=0.0):
    srv = net.get("srv")
    info("\n*** Scenario : video 6 Mbit/s + IoT 0.5 Mbit/s + best-effort 20 Mbit/s"
         " pendant %d s sur un lien de 10 Mbit/s\n" % DUREE)

    fichiers = {}
    for nom, _, port, _, _ in FLUX:
        fichiers[nom] = "/tmp/mp5_%d.json" % port
        srv.cmd("rm -f %s" % fichiers[nom])
        srv.cmd("iperf3 -s -p %d -1 -J --logfile %s &" % (port, fichiers[nom]))
    time.sleep(2)

    for _, hote, port, options, _ in FLUX:
        net.get(hote).cmd("iperf3 -c 10.0.0.4 -p %d %s -t %d > /dev/null 2>&1 &"
                          % (port, options, DUREE))

    info("*** Test en cours...\n")
    time.sleep(DUREE + 3)

    # Le rapport du best-effort peut arriver en retard (sa file est saturee)
    resultats = {}
    limite = time.time() + 40
    while time.time() < limite:
        for nom in fichiers:
            if nom not in resultats:
                r = lire_resultat(fichiers[nom])
                if r is not None:
                    resultats[nom] = r
        if len(resultats) == len(FLUX):
            break
        time.sleep(1)
    srv.cmd("pkill iperf3")
    for h in ("hvid", "hiot", "hbe"):
        net.get(h).cmd("pkill iperf3")

    lignes = ["", "Resultats %s(mesures cote serveur)" % (("[%s] " % etiquette) if etiquette else ""),
              "%-12s %-12s %-14s %-10s %-8s" % ("Slice", "Demande", "Recu (Mbit/s)", "Gigue (ms)", "Pertes"),
              "-" * 60]
    for nom, _, _, _, demande in FLUX:
        r = resultats.get(nom)
        if r is None:
            lignes.append("%-12s %-12s pas de rapport recu" % (nom, demande))
        else:
            lignes.append("%-12s %-12s %-14.2f %-10.2f %.1f %%" % (nom, demande, r[0], r[1], r[2]))
    texte = "\n".join(lignes) + "\n"

    # Resultats en JSON, relus par rapport.py pour la comparaison automatique
    if etiquette:
        donnees = {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "ping_pertes": ping_pertes,
                   "slices": {}}
        for nom, _, _, _, demande in FLUX:
            r = resultats.get(nom)
            donnees["slices"][nom] = None if r is None else {
                "demande": demande, "recu": round(r[0], 2),
                "gigue": round(r[1], 2), "pertes": round(r[2], 1)}
        with open(os.path.join(HERE, "resultats_%s.json" % etiquette), "w") as f:
            json.dump(donnees, f, indent=2)
    print(texte)
    with open(os.path.join(HERE, "resultats.txt"), "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S") + texte + "\n")


def main():
    mode_test = len(sys.argv) > 1 and sys.argv[1] == "test"
    etiquette = sys.argv[2] if len(sys.argv) > 2 else ""

    net = build()
    net.build()
    net.start()
    try:
        info("*** Attente de la connexion des 4 switches au controleur...\n")
        if not net.waitConnected(timeout=20):
            info("\n!!! Les switches ne trouvent pas le controleur sur 127.0.0.1:6653.\n"
                 "!!! Lance d'abord Ryu dans un autre terminal (voir README.md).\n")
            return

        subprocess.call(["bash", os.path.join(HERE, "qos.sh"), "s4-eth3"])

        info("*** Test de connectivite\n")
        pertes = net.pingAll()
        if pertes > 0:
            info("!!! Connectivite incomplete (%.0f %% de pertes)\n" % pertes)

        if mode_test:
            scenario(net, etiquette, pertes)
        else:
            CLI(net)
    finally:
        subprocess.call("ovs-vsctl --if-exists clear port s4-eth3 qos", shell=True)
        net.stop()
        subprocess.call("ovs-vsctl --all destroy qos -- --all destroy queue", shell=True)


if __name__ == "__main__":
    setLogLevel("info")
    main()
