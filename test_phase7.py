"""Tests de la phase 7 (sans sudo) : la partie de lancer_5g.py qui ne demande pas Mininet.
Usage : python3 test_phase7.py"""
import json
import os
import tempfile

from slice_config import load
from lancer_5g import (ping_detail, DUREE, DEMANDES, sur_le_fil, parse_tc, diff_tc, mongo_pret, sans_couleurs, ue_slices, passerelle, parse_ue_ips, parse_ping, lire_iperf,
                       agreger, scenario, NF_ORDRE, UPFS, UES, G5, UERANSIM)

cfg = load("slices.json")
ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


# Plages des UE et UPF (depuis slices.json)
us = {sid: (str(net), upf) for sid, net, upf in ue_slices(cfg)}
check("3 slices avec UE", sorted(us) == ["embb", "mmtc", "urllc"])
check("embb -> 10.45.0.0/16 servie par upf1", us["embb"] == ("10.45.0.0/16", "upf1"))
check("urllc -> upf2, mmtc -> upf3", us["urllc"][1] == "upf2" and us["mmtc"][1] == "upf3")
check("ogstun de upf1 = 10.45.0.1/16", passerelle("10.45.0.0/16") == ("10.45.0.1", 16))

# Même passerelle que dans les configs 5G générées (UPF et SMF)
for upf, sid in (("upf1", "embb"), ("upf2", "urllc"), ("upf3", "mmtc")):
    texte = open(os.path.join(G5, "upf", upf + ".yaml")).read()
    gw = passerelle(us[sid][0])[0]
    check("%s.yaml : plage %s et passerelle %s" % (upf, us[sid][0], gw),
          us[sid][0] in texte and gw in texte)

# Adresses des UE lues dans 'ip -4 -o addr show' (ran)
sortie = """1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever
2: ran-eth0    inet 10.0.0.1/24 brd 10.0.0.255 scope global ran-eth0\\       valid_lft forever
5: uesimtun0    inet 10.45.0.2/32 scope global uesimtun0\\       valid_lft forever
6: uesimtun1    inet 10.46.0.2/32 scope global uesimtun1\\       valid_lft forever
"""
sortie += "".join("%d: uesimtun%d    inet 10.47.0.%d/32 scope global uesimtun%d\n" % (7 + i, 2 + i, 21 - i, 2 + i)
                  for i in range(20))
ips = parse_ue_ips(cfg, sortie)
check("UE embb = 10.45.0.2", ips["embb"] == ["10.45.0.2"])
check("UE urllc = 10.46.0.2", ips["urllc"] == ["10.46.0.2"])
check("20 UE mmtc, triés", len(ips["mmtc"]) == 20 and ips["mmtc"][0] == "10.47.0.2"
      and ips["mmtc"][-1] == "10.47.0.21")
check("ran-eth0 (10.0.0.1) n'est pas un UE", "10.0.0.1" not in sum(ips.values(), []))
check("aucune interface UE -> listes vides", parse_ue_ips(cfg, "") == {"embb": [], "urllc": [], "mmtc": []})

# MongoDB prêt : on lit le code de retour, même si la sortie est colorée
check("MongoDB prêt : RC=0", mongo_pret("RC=0\r\n"))
check("MongoDB pas prêt : RC=1", not mongo_pret("RC=1\r\n"))
check("MongoDB : RC=0 trouvé malgré les couleurs", mongo_pret("\x1b[33m1\x1b[39m\r\nRC=0\r\n"))
check("MongoDB : RC=10 n'est pas RC=0", not mongo_pret("RC=10"))
check("couleurs retirées", sans_couleurs("*** \x1b[33m22\x1b[39m abonnes") == "*** 22 abonnes")

# Ping
p = parse_ping("14 packets transmitted, 14 received, 0% packet loss, time 13017ms\n"
               "rtt min/avg/max/mdev = 8.412/9.873/12.004/0.910 ms")
check("ping : latence moyenne 9.873 ms, 0 % pertes", p == (9.873, 0.0))
sortie_ping = """64 bytes from 10.46.0.2: icmp_seq=1 ttl=63 time=3012 ms
64 bytes from 10.46.0.2: icmp_seq=2 ttl=63 time=2012 ms
64 bytes from 10.46.0.2: icmp_seq=3 ttl=63 time=16.2 ms
64 bytes from 10.46.0.2: icmp_seq=4 ttl=63 time=14.8 ms
64 bytes from 10.46.0.2: icmp_seq=5 ttl=63 time=15.0 ms
5 packets transmitted, 5 received, 0% packet loss, time 4005ms
rtt min/avg/max/mdev = 14.8/1014.0/3012/1200 ms"""
pd = ping_detail(sortie_ping)
check("ping détaillé : 5 latences, 1er ping 3012 ms", len(pd["rtts"]) == 5 and pd["premier"] == 3012.0)
check("ping détaillé : min 14.8, max 3012, médiane 16.2", (pd["min"], pd["max"], pd["mediane"]) == (14.8, 3012.0, 16.2))
check("ping détaillé : moyenne 1014 (gonflée par les 2 premiers)", abs(pd["moyenne"] - 1014.0) < 1e-9)
check("ping détaillé : médiane paire", ping_detail("time=10 ms\ntime=20 ms\n0% packet loss")["mediane"] == 15.0)
check("ping détaillé sans réponse : None", ping_detail("100% packet loss")["moyenne"] is None)
check("ping sans réponse : None, 100 %",
      parse_ping("14 packets transmitted, 0 received, 100% packet loss") == (None, 100.0))

# Rapport iperf3 (UDP, côté serveur)
rapport = {"intervals": [{"sum": {"bytes": 750000, "seconds": 1.0}}] * 4,
           "end": {"sum": {"jitter_ms": 1.5, "lost_percent": 2.0, "bits_per_second": 0}}}
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    json.dump(rapport, f)
r = lire_iperf(f.name)
os.remove(f.name)
check("iperf3 : 6 Mbit/s, gigue 1.5, pertes 2 %", r is not None and abs(r[0] - 6.0) < 1e-9
      and r[1:] == (1.5, 2.0))
check("iperf3 : fichier absent -> None", lire_iperf("/nonexistent.json") is None)

# Agrégation des 20 capteurs
a = agreger([(0.04, 1.0, 0.0)] * 19 + [None])
check("mmtc : 19 rapports sur 20, total 0.76 Mbit/s", a[3] == 19 and abs(a[0] - 0.76) < 1e-9)
check("aucun rapport -> None", agreger([None, None]) is None)

# Scénario de mesure
fl = scenario(ips)
ports = [f["port"] for f in fl]
check("23 flux (1 embb + 1 urllc + 20 mmtc + 1 best-effort)", len(fl) == 23)
check("ports tous différents", len(set(ports)) == len(ports))
check("embb : srv -> 10.45.0.2, 5,5 Mbit/s en paquets de 1300 o",
      any(f["groupe"] == "embb" and f["client"] == "srv" and f["dst"] == "10.45.0.2"
          and "-b 5500K -l 1300" in f["opts"] for f in fl))
check("capteurs : 20 kbit/s chacun, paquets de 100 o",
      all("-b 20K -l 100" in f["opts"] for f in fl if f["groupe"] == "mmtc"))
check("best-effort : hbe -> ran 20 Mbit/s",
      any(f["groupe"] == "best-effort" and f["client"] == "hbe" and f["dst"] == "10.0.0.1"
          and "-b 20000K" in f["opts"] for f in fl))
# Chaque slice 5G doit tenir dans son minimum SUR LE FIL (surcoût GTP-U compris)
mins = {s["id"]: s["min_mbps"] for s in cfg["slices"]}
fil = {g: sur_le_fil(*DEMANDES[g]) for g in ("embb", "urllc", "mmtc")}
fil["mmtc"] *= 20
check("surcoût : 1 Mbit/s en paquets de 200 o = 1,43 Mbit/s sur le fil", abs(sur_le_fil(1, 200) - 1.43) < 1e-9)
check("ancien scénario (mesure n°1) dépassait : urllc 1M/200 o > 1, mmtc 20x40k/100 o > 1",
      sur_le_fil(1, 200) > mins["urllc"] and 20 * sur_le_fil(0.04, 100) > mins["mmtc"])
for g in ("embb", "urllc", "mmtc"):
    check("%s : %.2f Mbit/s sur le fil <= minimum %s" % (g, fil[g], mins[g]), fil[g] <= mins[g])

# Compteurs tc des files HTB (OVS : file N = classe 1:N+1, en hexadécimal)
tc_txt = """class htb 1:1 parent 1:fffe prio 0 rate 6Mbit ceil 10Mbit burst 1563b cburst 1563b 
 Sent 15000000 bytes 10000 pkt (dropped 0, overlimits 0 requeues 0) 
 backlog 0b 0p requeues 0
class htb 1:fffe root rate 10Mbit ceil 10Mbit burst 1600b cburst 1600b 
 Sent 99999999 bytes 99999 pkt (dropped 0, overlimits 0 requeues 0) 
class htb 1:5 parent 1:fffe prio 0 rate 1Mbit ceil 3Mbit burst 1600b cburst 1600b 
 Sent 2500000 bytes 2000 pkt (dropped 31377, overlimits 0 requeues 0) 
class htb 1:a parent 1:fffe prio 0 rate 1Mbit ceil 1Mbit burst 1600b cburst 1600b 
 Sent 10 bytes 1 pkt (dropped 0, overlimits 0 requeues 0) 
"""
tc = parse_tc(tc_txt)
check("tc : classe 1:1 = file q0", tc.get(0) == (15000000, 10000, 0))
check("tc : classe 1:5 = file q4, 31377 rejetés", tc.get(4) == (2500000, 2000, 31377))
check("tc : classe 1:a (hexadécimal) = file q9", 9 in tc)
check("tc : racine 1:fffe ignorée", len(tc) == 3)
d = diff_tc({0: (5000000, 0, 0)}, {0: (15000000, 0, 4)}, 10)
check("tc : 10 Mo en 10 s = 8 Mbit/s, 4 rejetés", abs(d[0][0] - 8.0) < 1e-9 and d[0][1] == 4)
import inspect, lancer_5g
src = inspect.getsource(lancer_5g.mesurer)
check("tc : divisé par DUREE (%d s de trafic), pas par la durée totale" % DUREE,
      "diff_tc(tc_avant, tc_apres, DUREE)" in src and "t0 = time.time()" not in src)

# Fichiers nécessaires au lancement
for nf in NF_ORDRE:
    conf = os.path.join(G5, "cp", nf + ".yaml")
    check("config %s trouvée" % nf, os.path.exists(conf) or os.path.exists("/etc/open5gs/%s.yaml" % nf))
check("binaires open5gs présents", all(os.path.exists("/usr/bin/open5gs-%sd" % n) for n in NF_ORDRE + ["upf"]))
check("nr-gnb et nr-ue présents (%s)" % UERANSIM,
      all(os.path.exists(os.path.join(UERANSIM, b)) for b in ("nr-gnb", "nr-ue")))
check("configs ran présentes", all(os.path.exists(os.path.join(G5, "ran", u + ".yaml")) for u, _ in UES)
      and os.path.exists(os.path.join(G5, "ran", "gnb.yaml")))
check("22 UE lancés au total", sum(n for _, n in UES) == 22)
check("3 UPF", UPFS == ["upf1", "upf2", "upf3"])

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
