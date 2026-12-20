"""Tests de l'etape 4 (agent ML) sans sudo ni Mininet.
Un faux Ryu (/stats, /slices) applique le VRAI controle d'admission de slice_config.py.
Usage : .venv/bin/python -B ml/test_ml_agent.py"""
import copy
import http.server
import json
import os
import sys
import threading
import urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
sys.path.insert(0, os.path.dirname(ICI))
import agent  # noqa: E402
import slice_config  # noqa: E402

ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


cfg = slice_config.load(os.path.join(os.path.dirname(ICI), "slices.json"))
base = agent.base_de(cfg)
CAP = cfg["link_capacity_mbps"]


def somme_min(conf):
    return sum(conf.get(sid, base[sid])[0] for sid in base)


# --- plan ---------------------------------------------------------------------------
check("supplement max = 0,5 libre + 0,8 best-effort + 0,2 mmtc = 1,5", agent.supplement_max(base, CAP) == 1.5)
p = agent.plan(base, CAP, 6.0)
check("besoin <= 6 : configuration de depart", p == {"embb": (6, 10), "best-effort": (1, 3), "mmtc": (1, 2)})
p = agent.plan(base, CAP, 6.5)
check("6,5 : la marge libre suffit (6,49 : somme touchant 10 evitee), best-effort garde son minimum", p["embb"][0] == 6.49 and p["best-effort"][0] == 1)
p = agent.plan(base, CAP, 7.0)
check("7,0 : best-effort 1 -> 0,5 (video 6,99)", p["embb"][0] == 6.99 and p["best-effort"][0] == 0.5 and p["mmtc"][0] == 1)
p = agent.plan(base, CAP, 9.0)
check("9,0 : borne a 7,49 (marge d'arrondi) ; best-effort 0,2 ; mmtc 0,8", p["embb"][0] == 7.49 and p["best-effort"][0] == 0.2
      and p["mmtc"][0] == 0.8)
check("9,0 : plafond best-effort abaisse a 0,5", p["best-effort"][1] == 0.5)
check("robot et signalisation jamais dans le plan", "urllc" not in p and "control" not in p)
mauvais = []
for b in [x / 100 for x in range(400, 1000)]:
    p = agent.plan(base, CAP, b)
    c = slice_config.load(os.path.join(os.path.dirname(ICI), "slices.json"))
    try:                                    # le VRAI controle d'admission, slice par slice
        for sid, (mn, mx) in agent.ordre({k: base[k] for k in p}, p):
            c = slice_config.update_slice(c, sid, {"min_mbps": mn, "max_mbps": mx})
    except slice_config.ConfigError:
        mauvais.append(b)
    if p["best-effort"][1] < p["best-effort"][0]:
        mauvais.append(b)
check("besoin de 4 a 10 par pas de 0,01 : jamais refuse par l'admission (bug du 6,69 corrige)%s"
      % ("" if not mauvais else " %s" % mauvais[:5]), not mauvais)
p = agent.plan(base, CAP, 6.69)
check("6,69 : accepte (somme exacte <= 10)", agent.somme_ryu(base, p) <= CAP)

# --- ordre : la somme ne depasse jamais 10 entre deux appels ------------------------
def rejoue(actuel, nouveau):
    conf = dict(actuel)
    for sid, v in agent.ordre(actuel, nouveau):
        conf[sid] = v
        if somme_min(conf) > CAP + 1e-9:
            return False
    return conf == dict(actuel, **nouveau)


depart = {sid: base[sid] for sid in ("embb", "best-effort", "mmtc")}
haut = agent.plan(base, CAP, 9)
check("ordre en montee : best-effort/mmtc d'abord, video ensuite", agent.ordre(depart, haut)[-1][0] == "embb")
check("ordre en descente : video d'abord", agent.ordre(haut, depart)[0][0] == "embb")
check("montee puis descente sans depasser 10", rejoue(depart, haut) and rejoue(haut, depart))

# --- demande estimee --------------------------------------------------------------------
pt = {"t": 1, "mbps": {"0": 7.0, "4": 1.2}, "drops": {"0": 100.0}}
check("demande estimee = 7 + 100 x 1386 x 8", abs(agent.demande_estimee(pt) - (7 + 100 * 1386 * 8 / 1e6)) < 1e-9)
check("file absente -> 0", agent.demande_estimee({"mbps": {}, "drops": {}}, q=3) == 0)
check("entree de s4 donnee par Ryu -> prioritaire (8,6)",
      agent.demande_estimee(dict(pt, demand={"0": 8.6, "2": 0.5})) == 8.6)
check("entree sans la file 0 -> debit + rejets", abs(agent.demande_estimee(dict(pt, demand={"2": 0.5}))
                                                     - (7 + 100 * 1386 * 8 / 1e6)) < 1e-9)

# --- Decideur -----------------------------------------------------------------------------
calme, monte = [2.0] * 10, [2, 2, 2, 2, 3, 4, 5, 6, 7, 8]
d = agent.Decideur(base, CAP, predire=lambda f: 9.0, mode="statique")
check("statique : aucune action", d.decider(monte, 0)[2] == [])
d = agent.Decideur(base, CAP, predire=lambda f: 9.0 if f[-1] > 3 else 2.0, mode="reactif")
check("reactif au calme : aucune action", d.decider(calme, 0)[2] == [])
b, prev, ch = d.decider([2] * 9 + [6.8], 1)
check("reactif : suit la demande mesuree (6,8 + 0,3 -> 7,09)", b == 6.8 and dict(ch)["embb"][0] == 7.09)
d = agent.Decideur(base, CAP, predire=lambda f: 8.0, mode="ml")
b, prev, ch = d.decider([2] * 9 + [5.0], 1)
check("ml : agit sur la prevision (8) avant que la demande mesuree (5) depasse 6",
      prev == 8.0 and b == 8.0 and dict(ch)["embb"][0] == 7.49)
for sid, v in ch:
    d.applique(sid, v, 1)
d.predire = lambda f: 2.0
check("ml : lissage, la plus haute des 3 dernieres previsions reste", d.decider(calme, 10)[0] == 8.0)
d.decider(calme, 11)
b, _, ch = d.decider(calme, 12)
check("ml : apres 3 s de prevision basse, on redescend", b == 2.0 and dict(ch)["embb"][0] == 6)
d2 = agent.Decideur(base, CAP, predire=lambda f: 2.0, mode="ml")
d2.actuel["embb"] = (7.5, 10)
d2.dernier_changement = 10
check("pas de baisse moins de 3 s apres un changement", d2.decider(calme, 11)[2] == []
      and d2.decider(calme, 13.5)[2] != [])
d3 = agent.Decideur(base, CAP, predire=lambda f: 6.15, mode="ml")
d3.actuel["embb"] = (6.3, 10)
check("ecart < 0,2 : pas de changement", d3.decider([6.0] * 10, 5)[2] == [])


# --- integration : faux Ryu avec le vrai controle d'admission ---------------------------
class FauxRyu(object):
    def __init__(self):
        self.cfg = copy.deepcopy(cfg)
        self.history = []
        self.refus = 0
        self.max_somme = slice_config.total_min(self.cfg)


ryu = FauxRyu()


class Gestion(http.server.BaseHTTPRequestHandler):
    def _rep(self, code, corps):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(corps).encode())

    def do_GET(self):
        if self.path == "/stats":
            self._rep(200, {"history": ryu.history[-120:]})
        elif self.path == "/slices":
            self._rep(200, {"slices": ryu.cfg["slices"]})
        else:
            self._rep(404, {})

    def do_PUT(self):
        sid = self.path.split("/")[-1]
        ch = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        try:
            ryu.cfg = slice_config.update_slice(ryu.cfg, sid, ch)
            ryu.max_somme = max(ryu.max_somme, slice_config.total_min(ryu.cfg))
            self._rep(200, slice_config.find_slice(ryu.cfg, sid))
        except slice_config.ConfigError as e:
            ryu.refus += 1
            self._rep(400, {"error": "refuse : %s" % e})

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Gestion)
threading.Thread(target=srv.serve_forever, daemon=True).start()
agent.RYU = "http://127.0.0.1:%d" % srv.server_port
agent.JOURNAUX = os.path.join("/tmp", "claude-1000", "test_agent_journaux") if os.path.isdir("/tmp/claude-1000") \
    else __import__("tempfile").mkdtemp()
agent.PORT_AGENT = 0

a = agent.Agent("reactif")
a.foret = None
a.dec.predire = lambda f: f[-1] + 2.0        # "modele" de test : prevoit +2
a.changer_mode("ml")
demandes = [2.0] * 12 + [3, 4, 5, 6, 7, 8, 9, 9, 9, 9, 9, 9] + [7, 5, 3, 2] + [2.0] * 10
embb_min = []
for i, dm in enumerate(demandes):
    ryu.history.append({"t": float(i), "mbps": {"0": dm, "4": 1.0}, "drops": {"0": 0.0}})
    a.tour()
    a.dec.dernier_changement -= 5             # on ne veut pas attendre 3 s reelles entre deux baisses
    embb_min.append(a.dec.actuel["embb"][0])
reel = {s["id"]: s for s in ryu.cfg["slices"]}
check("integration : aucun refus du controle d'admission", ryu.refus == 0)
check("integration : somme des minimums jamais > 10 (max %.2f)" % ryu.max_somme, ryu.max_somme <= CAP + 1e-9)
check("integration : la video monte a 7,49 pendant la pointe", max(embb_min) == 7.49)
check("integration : monte avant que la demande atteigne 6 (anticipation)",
      embb_min[demandes.index(5)] > 6)
check("integration : retour a la configuration de depart au calme",
      (reel["embb"]["min_mbps"], reel["best-effort"]["min_mbps"], reel["best-effort"]["max_mbps"],
       reel["mmtc"]["min_mbps"]) == (6, 1, 3, 1))
check("integration : robot jamais modifie", (reel["urllc"]["min_mbps"], reel["urllc"]["max_mbps"]) == (1, 2))
e = a.etat()
check("etat : historique, decisions, mode", e["mode"] == "ml" and len(e["historique"]) == len(demandes)
      and any("prevision" in x["texte"] for x in e["decisions"]))

# refus : le faux Ryu a deja une autre slice qui prend la marge -> l'admission refuse, l'agent le note
ryu.cfg = slice_config.update_slice(ryu.cfg, "control", {"min_mbps": 1.0, "max_mbps": 1.0})
a.dec.actuel = {sid: base[sid] for sid in ("embb", "best-effort", "mmtc")}
ryu.history.append({"t": 999.0, "mbps": {"0": 9.0, "4": 1.0}, "drops": {"0": 0.0}})
a.tour()
check("refus de l'admission note dans les decisions",
      ryu.refus >= 1 and any(not x["ok"] for x in a.etat()["decisions"]))

# serveur de l'agent : etat + changement de mode
s = agent.serveur(a)
url = "http://127.0.0.1:%d/ml" % s.server_port
etat = json.loads(urllib.request.urlopen(url + "/state").read())
check("GET /ml/state", etat["mode"] == "ml" and "importance" in etat)
req = urllib.request.Request(url + "/mode", data=b'{"mode": "statique"}', method="POST")
r = urllib.request.urlopen(req)
check("POST /ml/mode statique + en-tete CORS", json.loads(r.read())["mode"] == "statique"
      and r.headers["Access-Control-Allow-Origin"] == "*" and a.dec.mode == "statique")
try:
    urllib.request.urlopen(urllib.request.Request(url + "/mode", data=b'{"mode": "x"}', method="POST"))
    check("mode inconnu refuse", False)
except urllib.error.HTTPError as err:
    check("mode inconnu refuse", err.code == 400)
s.shutdown()
srv.shutdown()
a.csv.close()

print("\n%d OK, %d ECHEC" % (ok, fail))
sys.exit(1 if fail else 0)
