"""Tests de la phase 8 (bonus) : chemin de secours en cas de panne, refus d'admission.
Usage : python3 test_phase8.py   (sans sudo)"""
import subprocess
import sys

from slice_config import (load, ConfigError, candidate_paths, choose_path, path_links,
                          port_links)
from lancer_5g import rtts_par_seq, analyse_panne, mediane

cfg = load("slices.json")
by_id = {s["id"]: s for s in cfg["slices"]}
ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


S12, S24, S13, S34 = (frozenset(x) for x in ((1, 2), (2, 4), (1, 3), (3, 4)))

# Liens d'un chemin, port -> lien (mêmes LINKS que slicing.py)
check("liens de [1,2,4] = s1-s2 et s2-s4", path_links([1, 2, 4]) == {S12, S24})
LINKS = {(1, 2): 4, (1, 3): 5, (2, 1): 1, (2, 4): 2, (3, 1): 1, (3, 4): 2, (4, 2): 1, (4, 3): 2}
pl = port_links(LINKS)
check("s1 port 4 -> lien s1-s2", pl[(1, 4)] == S12)
check("s2 port 1 -> lien s1-s2 (l'autre bout)", pl[(2, 1)] == S12)
check("s4 port 2 -> lien s3-s4", pl[(4, 2)] == S34)
check("port vers un hôte (s1 port 1) : pas un lien", (1, 1) not in pl)

# Chemins candidats : celui de la slice d'abord
check("urllc s4->s1 : [4,2,1] puis secours [4,3,1]",
      candidate_paths(cfg, by_id["urllc"], 4, 1) == [[4, 2, 1], [4, 3, 1]])
check("embb s4->s1 : [4,3,1] puis [4,2,1]",
      candidate_paths(cfg, by_id["embb"], 4, 1) == [[4, 3, 1], [4, 2, 1]])

# Choix selon les pannes
cu = candidate_paths(cfg, by_id["urllc"], 4, 1)
ce = candidate_paths(cfg, by_id["embb"], 4, 1)
check("aucune panne : urllc par s2, pas de repli", choose_path(cu, set()) == ([4, 2, 1], False))
check("panne s1-s2 : urllc reroutée par s3 (repli)", choose_path(cu, {S12}) == ([4, 3, 1], True))
check("panne s2-s4 : urllc reroutée par s3", choose_path(cu, {S24}) == ([4, 3, 1], True))
check("panne s1-s2 : embb (déjà par s3) inchangée", choose_path(ce, {S12}) == ([4, 3, 1], False))
check("panne s1-s3 : embb reroutée par s2", choose_path(ce, {S13}) == ([4, 2, 1], True))
check("panne s1-s2 et s1-s3 : aucun chemin", choose_path(cu, {S12, S13}) == (None, True))
check("même switch : jamais coupé", choose_path([[4]], {S12, S13}) == ([4], False))

# Refus d'admission
try:
    load("slices_refus.json")
    check("slices_refus.json refusé", False)
except ConfigError as e:
    check("slices_refus.json refusé : somme 11.5 > 10", "11.5" in str(e) and "10" in str(e))
r = subprocess.run([sys.executable, "-B", "qos_from_slices.py", "slices_refus.json", "--dry-run"],
                   stdout=subprocess.PIPE, universal_newlines=True)
check("qos_from_slices refuse (code 1) et ne crée aucune file",
      r.returncode == 1 and "Refus d'admission" in r.stdout and "ovs-vsctl" not in r.stdout)
r = subprocess.run([sys.executable, "-B", "qos_from_slices.py", "slices.json", "--dry-run"],
                   stdout=subprocess.PIPE, universal_newlines=True)
check("slices.json toujours accepté (code 0)", r.returncode == 0 and "ovs-vsctl" in r.stdout)
src = open("slicing.py").read()
check("slicing.py : refus lisible + arrêt du contrôleur",
      "Configuration REFUSEE" in src and "os._exit(1)" in src)

# Analyse du ping pendant la panne (intervalle 0,2 s, coupure de 10 à 20 s)
sortie = "".join("64 bytes from 10.46.0.2: icmp_seq=%d ttl=63 time=%.1f ms\n" % (q, 15.0)
                 for q in range(1, 51))                       # avant : 15 ms
sortie += "".join("64 bytes from 10.46.0.2: icmp_seq=%d ttl=63 time=%.1f ms\n" % (q, 45.0)
                  for q in range(56, 101))                    # pendant : 51-55 perdus, puis 45 ms
sortie += "".join("64 bytes from 10.46.0.2: icmp_seq=%d ttl=63 time=%.1f ms\n" % (q, 15.0)
                  for q in range(101, 151))                   # après : 15 ms
rt = rtts_par_seq(sortie)
check("ping : 145 réponses lues", len(rt) == 145 and rt[56] == 45.0)
ph, coupure = analyse_panne(rt, 150, 10, 20)
check("avant : 50 envoyés, 50 reçus, 15 ms", ph["avant"] == (50, 50, 15.0))
check("pendant : 50 envoyés, 45 reçus, 45 ms (chemin s3)", ph["pendant"] == (50, 45, 45.0))
check("après : 50 envoyés, 50 reçus, 15 ms", ph["apres"] == (50, 50, 15.0))
check("plus longue coupure : 5 pings = 1,0 s", abs(coupure - 1.0) < 1e-9)
check("médiane vide -> None", mediane([]) is None)

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
