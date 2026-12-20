"""Tests de l'etape 2 (ML) sans sudo : collecte de /stats et construction des exemples.
Usage : python3 -B ml/test_ml_collecte.py"""
import http.server
import json
import os
import sys
import tempfile
import threading
import time

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import collecte  # noqa: E402
import trafic  # noqa: E402

ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


def point(t, q0, d0=0.0):
    """Point comme dans l'historique de Ryu (cles JSON = texte)."""
    return {"t": t, "mbps": {"0": q0, "1": 0.9, "2": 0.7, "3": 0.01, "4": 2.0},
            "drops": {"0": d0, "1": 0, "2": 0, "3": 0, "4": 300.0}}


# Une ligne par seconde
t0 = 1000.0
pts = [point(1000.2, 2.0), point(1001.1, 4.0), point(1001.6, 6.0), point(1003.5, 7.0, 100.0)]
ls = collecte.par_seconde(pts, t0, 5)
check("5 secondes", [l["s"] for l in ls] == [0, 1, 2, 3, 4])
check("seconde 0 : 2 Mbit/s", ls[0]["mbps_q0"] == 2.0)
check("deux points dans la seconde 1 : moyenne 5", ls[1]["mbps_q0"] == 5.0)
check("seconde 2 sans point : reprend la precedente", ls[2]["mbps_q0"] == 5.0 and ls[2]["s"] == 2)
check("seconde 3 : rejets lus", ls[3]["drops_q0"] == 100.0 and ls[3]["drops_q4"] == 300.0)
check("point hors journee ignore", len(collecte.par_seconde([point(990, 1.0)], t0, 2)) == 2
      and collecte.par_seconde([point(990, 1.0)], t0, 2)[0]["mbps_q0"] == 0.0)

# Demande estimee = debit passe + rejets
check("demande estimee sans rejet = debit", collecte.demande_estimee(ls[0]) == 2.0)
d = collecte.demande_estimee(ls[3])        # 7 + 100 paquets/s x 1386 o x 8
check("demande estimee avec rejets : 7 + 1,11 Mbit/s", abs(d - (7 + 100 * 1386 * 8 / 1e6)) < 1e-9)

# Demande mesuree a l'entree de s4 (avant le goulot), si Ryu la donne
pe = [dict(point(t0 + 0.2, 6.0, 0.0), demand={"0": 8.5}), dict(point(t0 + 0.7, 6.0, 0.0), demand={"0": 8.7}),
      point(t0 + 1.5, 6.0, 0.0)]
le = collecte.par_seconde(pe, t0, 3)
check("entree : moyenne des points de la seconde (8,6)", le[0]["entree_q0"] == 8.6)
check("entree : prioritaire sur debit + rejets", collecte.demande_estimee(le[0]) == 8.6)
check("entree absente -> vide, et on revient a debit + rejets",
      le[1]["entree_q0"] == "" and collecte.demande_estimee(le[1]) == 6.0)
check("entree : file sans mesure -> vide", le[0]["entree_q4"] == "")
fic = os.path.join(tempfile.mkdtemp(), "stats.csv")
collecte.ecrire_csv(fic, le)
relu = collecte.lire_stats(fic)
check("entree : relue depuis le CSV (vide garde vide)", relu[0]["entree_q0"] == 8.6 and relu[1]["entree_q0"] == "")

# Exemples : fenetre 10 s, horizon 5 s
duree = 30
stats = [dict({"s": s}, **{"%s_q%d" % (c, q): 0.0 for q in range(5) for c in ("mbps", "drops")})
         for s in range(duree)]
for s in range(duree):
    stats[s]["mbps_q0"] = float(s)           # la demande estimee vaut s
prof = [(s, 1.3 * s, "calme" if s < 20 else "pointe") for s in range(duree)]
ex = collecte.construire_exemples(stats, prof)
check("nombre d'exemples = 30 - 10 + 1 - 5 = 16", len(ex) == 16)
e = ex[0]
check("premier exemple a t = 9, entrees 0..9", e["s"] == 9 and [e["x%d" % i] for i in range(10)] == list(range(10)))
check("cible = vraie demande sur le fil a t + 5", abs(e["cible"] - collecte.sur_le_fil(1.3 * 14)) < 1e-3)
check("phase de la cible", ex[-1]["phase_cible"] == "pointe" and e["phase_cible"] == "calme")
check("la cible ne sert jamais d'entree (pas de triche)",
      all(max(x["x%d" % i] for i in range(10)) <= x["s"] for x in ex))

# Dossier de journees -> exemples
with tempfile.TemporaryDirectory() as base:
    for g in (3, 4):
        d = os.path.join(base, "j%d" % g)
        os.makedirs(d)
        collecte.ecrire_csv(os.path.join(d, "stats.csv"), stats)
        trafic.ecrire_profil(os.path.join(d, "profil_embb.csv"), prof)
    os.makedirs(os.path.join(base, "j9"))     # journee ratee : ignoree
    tous = collecte.exemples_du_dossier(base)
    check("2 journees x 16 exemples", len(tous) == 32 and {x["journee"] for x in tous} == {3, 4})
    check("stats relues identiques", collecte.lire_stats(os.path.join(base, "j3", "stats.csv")) == stats)

# Collecteur contre un faux /stats sur 127.0.0.1
historique = [point(time.time(), 3.0)]


class FauxRyu(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        historique.append(point(time.time(), 3.0))
        corps = json.dumps({"history": historique[-120:]}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), FauxRyu)
threading.Thread(target=srv.serve_forever, daemon=True).start()
col = collecte.Collecteur("http://127.0.0.1:%d/stats" % srv.server_port, periode=0.2)
col.start()
time.sleep(1.1)
col.arreter()
srv.shutdown()
check("collecteur : points lus sans doublon (%d)" % len(col.points),
      len(col.points) >= 4 and len(col.points) == len({p["t"] for p in col.points.values()}))
check("collecteur : aucune erreur", col.erreurs == 0)
col2 = collecte.Collecteur("http://127.0.0.1:1/stats", periode=0.2)
col2.start()
time.sleep(0.5)
col2.arreter()
check("collecteur : Ryu absent -> erreurs comptees, pas de plantage", col2.erreurs >= 1 and not col2.points)

print("\n%d OK, %d ECHEC" % (ok, fail))
sys.exit(1 if fail else 0)
