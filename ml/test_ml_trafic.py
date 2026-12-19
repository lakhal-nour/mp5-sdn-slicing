"""Tests de l'etape 1 (ML) sans sudo : profils, codage des paquets, fusion,
et un vrai envoi/reception UDP sur 127.0.0.1.  Usage : python3 -B ml/test_ml_trafic.py"""
import os
import sys
import tempfile
import threading

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
sys.path.insert(0, os.path.dirname(ICI))
import trafic  # noqa: E402
from lancer_5g import sur_le_fil  # noqa: E402

ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


# Profils : reproductibles, differents d'une graine a l'autre, bornes
p1, p1b, p2 = trafic.profil_journee(1), trafic.profil_journee(1), trafic.profil_journee(2)
check("meme graine -> meme journee", p1 == p1b)
check("graines differentes -> journees differentes", p1 != p2)
check("180 secondes", len(p1) == 180 and [x[0] for x in p1] == list(range(180)))
phases = [x[2] for x in p1]
check("les 4 phases dans l'ordre", [ph for i, ph in enumerate(phases) if i == 0 or ph != phases[i - 1]]
      == ["calme", "montee", "pointe", "descente", "calme"])
check("debits positifs", all(x[1] > 0 for x in p1))

for g in range(1, 31):
    p = trafic.tirer_journee(g)
    fin = p["debut_montee"] + p["montee"] + p["plateau"] + p["descente"]
    if not (fin <= 170 and p["plateau"] >= 10 and 7.0 <= p["pointe"] <= 8.5):
        break
check("30 journees : finissent au calme, plateau >= 10 s, pointe 7 a 8,5", g == 30)

# La pointe depasse le minimum de 6 Mbit/s SUR LE FIL (sinon le ML n'aurait rien a faire),
# le calme reste bien en dessous
pointe = [x[1] for x in p1 if x[2] == "pointe"]
calme = [x[1] for x in p1 if x[2] == "calme"]
check("pointe sur le fil > 6 Mbit/s (%.1f)" % sur_le_fil(min(pointe), 1300), sur_le_fil(min(pointe), 1300) > 6)
check("calme sur le fil < 4 Mbit/s", sur_le_fil(max(calme), 1300) < 4)

# Paquets
check("8 Mbit/s en 1300 o -> 769 paquets/s", trafic.paquets_par_seconde(8, 1300) == 769)
pk = trafic.coder(42, 7, 1234.5, 1300)
check("paquet de 1300 octets", len(pk) == 1300)
check("decodage", trafic.decoder(pk) == (42, 7, 1234.5))
check("paquet trop court ignore", trafic.decoder(b"abc") is None)

# Fusion et resume
prof = [(0, 1.04, "calme"), (1, 1.04, "pointe"), (2, 1.04, "pointe")]
env = {0: 100, 1: 100, 2: 100}
rec = {0: (100, 3.0), 1: (50, 40.0)}          # seconde 2 : rien recu
f = trafic.fusionner(prof, env, rec, 1300)
check("fusion : pertes 0 / 50 / 100 %", [l["pertes"] for l in f] == [0.0, 50.0, 100.0])
check("fusion : recu en Mbit/s", f[0]["recu"] == 1.04 and f[1]["recu"] == 0.52)
check("fusion : delai absent si rien recu", f[2]["delai_ms"] is None)
r = trafic.resume_par_phase(f)
check("resume : calme 0 %, pointe 75 %", r["calme"][0] == 0.0 and r["pointe"][0] == 75.0)
check("mediane", trafic.mediane([3, 1, 2]) == 2 and trafic.mediane([1, 2, 3, 4]) == 2.5)

# Profils sur disque
with tempfile.TemporaryDirectory() as d:
    chemin = os.path.join(d, "p.csv")
    trafic.ecrire_profil(chemin, p1)
    check("profil relu identique", trafic.lire_profil(chemin) == p1)

    # Vrai envoi/reception sur la boucle locale : 3 s a 2 Mbit/s
    port = 47000 + os.getpid() % 1000
    rec_csv, env_csv = os.path.join(d, "r.csv"), os.path.join(d, "e.csv")
    t = threading.Thread(target=trafic.recevoir, args=("127.0.0.1", port, 5, rec_csv))
    t.start()
    import time
    time.sleep(0.5)               # le recepteur doit etre pret avant l'envoi
    prof = trafic.profil_constant(2.0, 3)
    trafic.emettre("127.0.0.1", port, prof, 1300, env_csv)
    t.join()
    lignes = trafic.fusionner(prof, trafic.lire_envoyes(env_csv), trafic.lire_recus(rec_csv), 1300)
    check("boucle locale : 192 paquets/s envoyes", all(trafic.lire_envoyes(env_csv)[s] == 192 for s in range(3)))
    check("boucle locale : ~2 Mbit/s recus, 0 % de pertes",
          all(abs(l["recu"] - 2.0) < 0.05 and l["pertes"] == 0.0 for l in lignes))
    check("boucle locale : delai < 50 ms", all(l["delai_ms"] is not None and l["delai_ms"] < 50 for l in lignes))

print("\n%d OK, %d ECHEC" % (ok, fail))
sys.exit(1 if fail else 0)
