#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MP5 - Cree les files HTB du goulot a partir du fichier de slices.

Une file par slice (numero = "queue"), avec min-rate / max-rate = min_mbps / max_mbps,
le tout plafonne a link_capacity_mbps. Le port est deduit du goulot
("bottleneck" : s1 port 1 -> s1-eth1). Le fichier est d'abord valide
(controle d'admission compris) : s'il est incoherent, rien n'est cree.

Usage :
  sudo python3 qos_from_slices.py [slices.json] [port]
  python3 qos_from_slices.py [slices.json] --dry-run    -> affiche la commande seulement
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import slice_config


def bits(mbps):
    """Mbit/s -> bit/s (entier, comme l'attend OVS)."""
    return int(round(mbps * 1000000))


def port_name(cfg):
    """Goulot s1 port 1 -> 's1-eth1' (nommage de Mininet)."""
    b = cfg["bottleneck"]
    return "%s-eth%d" % (b["switch"], b["port"])


def queues(cfg):
    """Liste triee de (numero de file, id de slice, min bit/s, max bit/s)."""
    return sorted((s["queue"], s["id"], bits(s["min_mbps"]), bits(s["max_mbps"]))
                  for s in cfg["slices"])


def build_command(cfg, port=None):
    port = port or port_name(cfg)
    qs = queues(cfg)
    cmd = ["ovs-vsctl", "--", "set", "port", port, "qos=@qos",
           "--", "--id=@qos", "create", "qos", "type=linux-htb",
           "other-config:max-rate=%d" % bits(cfg["link_capacity_mbps"])]
    cmd += ["queues:%d=@q%d" % (q, q) for q, _, _, _ in qs]
    for q, _, mn, mx in qs:
        cmd += ["--", "--id=@q%d" % q, "create", "queue",
                "other-config:min-rate=%d" % mn, "other-config:max-rate=%d" % mx]
    return port, cmd


def main(argv):
    dry = "--dry-run" in argv
    args = [a for a in argv if a != "--dry-run"]
    path = args[0] if args else os.path.join(HERE, "slices.json")
    try:
        cfg = slice_config.load(path)
    except slice_config.ConfigError as e:
        print("!!! Refus d'admission (%s) : %s" % (os.path.basename(path), e))
        print("!!! Aucune file n'est creee.")
        return 1
    port, cmd = build_command(cfg, args[1] if len(args) > 1 else None)
    if dry:
        print(" ".join(cmd))
        return 0
    if subprocess.call(cmd, stdout=subprocess.DEVNULL) != 0:
        print("!!! Echec de la creation des files sur %s" % port)
        return 1
    print("*** QoS : %d files creees sur %s (%s)" % (
        len(queues(cfg)), port,
        ", ".join("q%d %s %g-%g Mbit/s" % (q, sid, mn / 1e6, mx / 1e6)
                  for q, sid, mn, mx in queues(cfg))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
