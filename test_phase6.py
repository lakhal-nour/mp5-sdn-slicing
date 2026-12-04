"""Tests de la phase 6 : files HTB generees depuis le fichier de slices.
Usage : python3 test_phase6.py   (sans sudo : rien n'est cree)"""
import copy
from slice_config import load, ConfigError, validate
from qos_from_slices import build_command, queues, port_name, bits

ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


cfg = load("slices.json")
port, cmd = build_command(cfg)
texte = " ".join(cmd)

# Partie 2
check("port du goulot = s1-eth1", port == "s1-eth1" and port_name(cfg) == "s1-eth1")
check("plafond total 10 Mbit/s", "other-config:max-rate=10000000 queues:" in texte)
check("5 files", texte.count("create queue") == 5)
check("files q0..q4 attachées à la QoS",
      all("queues:%d=@q%d" % (q, q) in texte for q in range(5)))
attendu = [(0, "embb", 6000000, 10000000), (1, "urllc", 1000000, 2000000),
           (2, "mmtc", 1000000, 2000000), (3, "control", 500000, 1000000),
           (4, "best-effort", 1000000, 3000000)]
check("débits par file (min/max en bit/s)", queues(cfg) == attendu)
check("0,5 Mbit/s -> 500000 bit/s", bits(0.5) == 500000)
check("q3 (control) min 500000 dans la commande",
      "--id=@q3 create queue other-config:min-rate=500000 other-config:max-rate=1000000" in texte)
check("numéros de file = ceux de slices.json",
      sorted(q for q, _, _, _ in queues(cfg)) == sorted(s["queue"] for s in cfg["slices"]))
check("port forcé en argument", build_command(cfg, "s9-eth9")[0] == "s9-eth9")

# Partie 1 : doit reproduire exactement qos.sh
v1 = load("slices_v1.json")
port1, cmd1 = build_command(v1)
t1 = " ".join(cmd1)
check("partie 1 : port s4-eth3", port1 == "s4-eth3")
check("partie 1 : 3 files comme qos.sh", t1.count("create queue") == 3)
check("partie 1 : mêmes débits que qos.sh", queues(v1) == [
    (0, "video", 6000000, 10000000), (1, "iot", 1000000, 2000000),
    (2, "best-effort", 1000000, 3000000)])

# Contrôle d'admission : une config refusée ne produit aucune file
c = copy.deepcopy(cfg)
c["slices"][0]["min_mbps"] = 7
try:
    validate(c)
    check("config refusée (minimums 10,5 > 10) avant toute création", False)
except ConfigError:
    check("config refusée (minimums 10,5 > 10) avant toute création", True)

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
