# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 4 : l'agent qui regle les slices tout seul (boucle fermee).

Chaque seconde :
  1. il lit GET /stats (Ryu) : demande estimee de la video = debit de la file q0 + paquets rejetes ;
  2. il calcule le "besoin" de la video selon le mode :
       statique : ne fait rien (configuration de slices.json) ;
       reactif  : besoin = demande mesuree MAINTENANT (une regle simple, sans ML) ;
       ml       : besoin = demande PREVUE dans 5 s par la Random Forest (ml/modele_foret.pkl) ;
  3. il en deduit les minimums (plan) et les envoie par PUT /slices. La video prend d'abord la
     marge libre (somme des minimums 9,5 / 10), puis la part du best-effort, puis un peu des
     capteurs ; le robot (urllc) et la signalisation ne sont jamais touches. Le controle
     d'admission de Ryu refuse tout depassement : c'est le garde-fou de l'IA.

  .venv/bin/python -B ml/agent.py [--mode statique|reactif|ml]
  Etat en direct : http://127.0.0.1:8081/ml/state ; changer de mode : POST /ml/mode {"mode": "ml"}
  Journal seconde par seconde : ml/journaux/agent_<date>.csv. Ctrl+C : remet slices.json.
"""
import argparse
import csv
import json
import os
import pickle
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ML = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ML)
import modele  # noqa: E402

RYU = "http://127.0.0.1:8080"
PORT_AGENT = 8081
SLICES_FILE = os.path.join(os.path.dirname(ML), "slices.json")
MODELE = os.path.join(ML, "modele_foret.pkl")
JOURNAUX = os.path.join(ML, "journaux")
MODES = ("statique", "reactif", "ml")

OCTETS_FIL_EMBB = 1300 + 86     # paquet video + en-tetes GTP-U (comme ml/collecte.py)
MARGE = 0.3                     # Mbit/s ajoutes au besoin
PLANCHERS = {"best-effort": 0.2, "mmtc": 0.8}   # minimums les plus bas autorises
BE_MAX_BAS = 0.5                # plafond du best-effort quand la video a tout le supplement
SEUIL = 0.2                     # on ne change pas pour moins que ca (Mbit/s)
INTERVALLE_BAISSE = 3           # s entre deux baisses (on monte tout de suite, on descend doucement)
LISSAGE = 3                     # mode ml : on garde la plus haute prevision des 3 dernieres s


# ----------------------------------------------------------------------
# Fonctions pures (testees par ml/test_ml_agent.py)
# ----------------------------------------------------------------------
def base_de(cfg):
    """{slice: (min, max)} de la configuration de depart."""
    return {s["id"]: (s["min_mbps"], s["max_mbps"]) for s in cfg["slices"]}


def supplement_max(base, capacite):
    marge = capacite - sum(mn for mn, _ in base.values())
    return round(marge + sum(base[sid][0] - p for sid, p in PLANCHERS.items()), 3)


def plan(base, capacite, embb_min):
    """Minimums/plafonds de embb, best-effort et mmtc pour donner 'embb_min' a la video.
    -> {slice: (min, max)} ; embb_min est borne entre son minimum de base et le maximum possible."""
    e0 = base["embb"][0]
    smax = supplement_max(base, capacite)
    supp = min(max(embb_min - e0, 0.0), smax)
    reste = supp - (capacite - sum(mn for mn, _ in base.values()))      # apres la marge libre
    be_min, be_max = base["best-effort"]
    mm_min, mm_max = base["mmtc"]
    if reste > 0:
        pris = min(reste, be_min - PLANCHERS["best-effort"])
        be_min -= pris
        reste -= pris
    if reste > 0:
        mm_min -= min(reste, mm_min - PLANCHERS["mmtc"])
    # le plafond du best-effort descend avec le supplement (sinon il emprunte quand meme)
    be_max = base["best-effort"][1] - (base["best-effort"][1] - BE_MAX_BAS) * (supp / smax if smax else 0)
    r = lambda v: round(v + 1e-9, 2)  # noqa: E731
    out = {"embb": (r(e0 + supp), base["embb"][1]),
           "best-effort": (r(be_min), r(max(be_max, be_min))),
           "mmtc": (r(mm_min), mm_max)}
    # Ryu additionne des nombres a virgule, dans un ordre qui change apres chaque modification :
    # 6,69 + ... peut donner 10,000000000000002 > 10 (refus). On garde donc une marge minuscule
    # (valable quel que soit l'ordre) : si la somme touche 10, la video cede 0,01.
    while out["embb"][0] > e0 and somme_ryu(base, out) > capacite - 1e-6:
        out["embb"] = (round(out["embb"][0] - 0.01, 2), out["embb"][1])
    return out


def somme_ryu(base, changes):
    """Somme des minimums (ordre du fichier de slices)."""
    return sum(changes.get(sid, v)[0] for sid, v in base.items())


def ordre(actuel, nouveau):
    """Liste ordonnee des (slice, (min, max)) a envoyer : quand la video monte, on libere
    d'abord (best-effort, mmtc) puis on monte la video ; quand elle descend, l'inverse.
    Ainsi la somme des minimums ne depasse jamais la capacite entre deux appels."""
    changes = [(sid, v) for sid, v in nouveau.items() if actuel.get(sid) != v]
    monte = nouveau["embb"][0] > actuel["embb"][0]
    return sorted(changes, key=lambda c: (c[0] == "embb") == monte)


def demande_estimee(point, q=0):
    """Point de l'historique de /stats -> demande de la slice q sur le fil (Mbit/s).
    Mesure a l'entree de s4 (avant le goulot) si Ryu la donne, sinon debit de la file + rejets
    (comme ml/collecte.py : le modele voit la meme chose a l'entrainement et dans l'agent)."""
    e = point.get("demand") or {}
    if e.get(str(q), e.get(q)) is not None:
        return float(e.get(str(q), e.get(q)))
    m = point.get("mbps", {})
    d = point.get("drops", {})
    mbps = float(m.get(str(q), m.get(q, 0)) or 0)
    drops = float(d.get(str(q), d.get(q, 0)) or 0)
    return mbps + drops * OCTETS_FIL_EMBB * 8 / 1e6


class Decideur(object):
    """Choisit le minimum de la video a chaque seconde (sans reseau : testable)."""

    def __init__(self, base, capacite, predire=None, mode="ml"):
        self.base, self.capacite, self.predire = base, capacite, predire
        self.mode = mode
        self.actuel = {sid: base[sid] for sid in ("embb", "best-effort", "mmtc")}
        self.dernier_changement = -1e9
        self.previsions = []          # dernieres previsions (lissage)

    def besoin(self, fenetre):
        """Besoin de la video (Mbit/s sur le fil) et prevision (ou None)."""
        maintenant = fenetre[-1]
        prev = None
        if self.predire is not None and len(fenetre) == modele.FENETRE:
            prev = max(0.0, float(self.predire(fenetre)))
            self.previsions = (self.previsions + [prev])[-LISSAGE:]
        if self.mode == "reactif":
            return maintenant, prev
        if self.mode == "ml" and prev is not None:
            return max(max(self.previsions), maintenant), prev
        return None, prev

    def decider(self, fenetre, t):
        """-> (besoin, prevision, liste ordonnee des changements a envoyer)."""
        besoin, prev = self.besoin(fenetre)
        if self.mode == "statique":
            cible = {sid: self.base[sid] for sid in self.actuel}
        elif besoin is None:
            return besoin, prev, []
        else:
            cible = plan(self.base, self.capacite, besoin + MARGE)
        ecart = cible["embb"][0] - self.actuel["embb"][0]
        if self.mode != "statique" and abs(ecart) < SEUIL:
            return besoin, prev, []
        if ecart < 0 and t - self.dernier_changement < INTERVALLE_BAISSE:
            return besoin, prev, []
        changes = ordre(self.actuel, cible)
        return besoin, prev, changes

    def applique(self, sid, valeurs, t):
        self.actuel[sid] = valeurs
        self.dernier_changement = t


# ----------------------------------------------------------------------
# Reseau : Ryu (client) et etat en direct (serveur sur le port 8081)
# ----------------------------------------------------------------------
def http(methode, chemin, corps=None, timeout=3):
    donnees = None if corps is None else json.dumps(corps).encode("utf-8")
    req = urllib.request.Request(RYU + chemin, data=donnees, method=methode,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except ValueError:
            return e.code, {"error": str(e)}


class Agent(object):
    def __init__(self, mode):
        with open(SLICES_FILE) as f:
            cfg = json.load(f)
        self.base = base_de(cfg)
        self.capacite = cfg["link_capacity_mbps"]
        self.foret, self.importance = None, {}
        if os.path.exists(MODELE):
            with open(MODELE, "rb") as f:
                m = pickle.load(f)
            self.foret = m["modele"]
            self.foret.set_params(n_jobs=1)     # une seule prevision a la fois : plus rapide sans threads
            self.importance = {n: round(float(v), 4) for n, v in
                               zip(m["noms"], self.foret.feature_importances_)}
        elif mode == "ml":
            sys.exit("Modele absent : lance d'abord .venv/bin/python -B ml/entrainer.py")
        predire = (lambda fen: self.foret.predict([modele.caracteristiques(fen)])[0]) if self.foret else None
        self.dec = Decideur(self.base, self.capacite, predire, mode)
        self.verrou = threading.Lock()
        self.historique = []          # points pour le tableau de bord (3 min)
        self.decisions = []           # 50 dernieres decisions
        self.dernier_t = None
        os.makedirs(JOURNAUX, exist_ok=True)
        self.chemin_csv = os.path.join(JOURNAUX, "agent_%s.csv" % time.strftime("%Y%m%d_%H%M%S"))
        self.csv = open(self.chemin_csv, "w", newline="")
        self.ecrivain = csv.writer(self.csv)
        self.ecrivain.writerow(["t", "mode", "demande", "prevision", "besoin", "embb_min",
                                "be_min", "be_max", "mmtc_min", "rejets_q0", "mbps_q4"])

    # --- decisions -------------------------------------------------------------
    def noter(self, texte, ok=True):
        d = {"t": round(time.time(), 1), "heure": time.strftime("%H:%M:%S"), "mode": self.dec.mode,
             "texte": texte, "ok": ok}
        with self.verrou:
            self.decisions = (self.decisions + [d])[-50:]
        print("%s [%s] %s%s" % (d["heure"], self.dec.mode, texte, "" if ok else "  -> REFUSE"))

    def envoyer(self, changes, t, raison):
        for sid, (mn, mx) in changes:
            code, rep = http("PUT", "/slices/%s" % sid, {"min_mbps": mn, "max_mbps": mx})
            if code == 200:
                self.dec.applique(sid, (mn, mx), t)
            else:
                self.noter("%s min %s max %s : %s" % (sid, mn, mx, rep.get("error", code)), ok=False)
                return False
        resume = ", ".join("%s %s/%s" % (sid, mn, mx) for sid, (mn, mx) in changes)
        self.noter("%s -> %s" % (raison, resume))
        return True

    def remettre_base(self):
        """Remet embb, best-effort et mmtc comme dans slices.json (dans le bon ordre)."""
        cible = {sid: self.base[sid] for sid in ("embb", "best-effort", "mmtc")}
        code, etat = http("GET", "/slices")
        if code == 200:
            for s in etat.get("slices", []):
                if s["id"] in self.dec.actuel:
                    self.dec.actuel[s["id"]] = (s["min_mbps"], s["max_mbps"])
        ch = ordre(self.dec.actuel, cible)
        if ch:
            self.envoyer(ch, time.time(), "configuration de slices.json")

    def changer_mode(self, mode):
        if mode not in MODES:
            return False
        self.dec.mode = mode
        self.dec.dernier_changement = -1e9
        self.noter("mode %s" % mode)
        if mode == "statique":
            self.remettre_base()
        return True

    # --- boucle ----------------------------------------------------------------
    def tour(self):
        code, stats = http("GET", "/stats")
        if code != 200:
            return
        hist = stats.get("history", [])
        if len(hist) < 1 or hist[-1]["t"] == self.dernier_t:
            return
        self.dernier_t = hist[-1]["t"]
        fen = [demande_estimee(p) for p in hist[-modele.FENETRE:]]
        t = time.time()
        besoin, prev, changes = self.dec.decider(fen, t)
        if changes:
            raison = {"reactif": "demande mesuree %.1f" % fen[-1],
                      "ml": "prevision %.1f (mesuree %.1f)" % (besoin, fen[-1])}.get(self.dec.mode, "statique")
            self.envoyer(changes, t, raison)
        a, p = self.dec.actuel, hist[-1]
        q4 = float(p["mbps"].get("4", 0) or 0)
        rej = float(p["drops"].get("0", 0) or 0)
        ligne = {"t": round(self.dernier_t, 1), "mode": self.dec.mode, "demande": round(fen[-1], 3),
                 "prevision": None if prev is None else round(prev, 3),
                 "besoin": None if besoin is None else round(besoin, 3),
                 "embb_min": a["embb"][0], "be_min": a["best-effort"][0], "be_max": a["best-effort"][1],
                 "mmtc_min": a["mmtc"][0], "rejets_q0": rej, "mbps_q4": q4}
        with self.verrou:
            self.historique = (self.historique + [ligne])[-180:]
        self.ecrivain.writerow([ligne[k] for k in ("t", "mode", "demande", "prevision", "besoin", "embb_min",
                                                   "be_min", "be_max", "mmtc_min", "rejets_q0", "mbps_q4")])
        self.csv.flush()

    def etat(self):
        with self.verrou:
            hist, dec = list(self.historique), list(self.decisions)
        # erreur de prevision : prevision faite il y a HORIZON s comparee a la demande d'aujourd'hui
        erreurs = []
        for i in range(modele.HORIZON, len(hist)):
            p = hist[i - modele.HORIZON]["prevision"]
            if p is not None:
                erreurs.append(abs(p - hist[i]["demande"]))
        erreurs = erreurs[-30:]
        return {"t": round(time.time(), 1), "mode": self.dec.mode, "modes": list(MODES),
                "modele": self.foret is not None, "horizon_s": modele.HORIZON,
                "erreur_30s": round(sum(erreurs) / len(erreurs), 3) if erreurs else None,
                "actuel": {k: list(v) for k, v in self.dec.actuel.items()},
                "base": {k: list(v) for k, v in self.base.items()},
                "historique": hist, "decisions": dec, "importance": self.importance}


def serveur(agent):
    class Gestion(BaseHTTPRequestHandler):
        def _repondre(self, code, corps):
            data = (json.dumps(corps, ensure_ascii=False) + "\n").encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")      # lu par le tableau de bord (8080)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self._repondre(204, {})

        def do_GET(self):
            if self.path.rstrip("/") == "/ml/state":
                self._repondre(200, agent.etat())
            else:
                self._repondre(404, {"error": "inconnu"})

        def do_POST(self):
            if self.path.rstrip("/") != "/ml/mode":
                return self._repondre(404, {"error": "inconnu"})
            try:
                n = int(self.headers.get("Content-Length", 0))
                mode = json.loads(self.rfile.read(n).decode("utf-8") or "{}").get("mode")
            except ValueError:
                return self._repondre(400, {"error": "JSON invalide"})
            if agent.changer_mode(mode):
                self._repondre(200, {"mode": mode})
            else:
                self._repondre(400, {"error": "mode inconnu (%s)" % ", ".join(MODES)})

        def log_message(self, *a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", PORT_AGENT), Gestion)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def main():
    ap = argparse.ArgumentParser(description="Agent ML de slicing")
    ap.add_argument("--mode", choices=MODES, default="ml")
    a = ap.parse_args()
    agent = Agent(a.mode)
    code, _ = http("GET", "/slices")
    if code != 200:
        sys.exit("Ryu ne repond pas sur %s (lance Ryu avec SLICING=1)" % RYU)
    serveur(agent)
    print("Agent ML : mode %s, modele %s, etat sur http://127.0.0.1:%d/ml/state, journal %s"
          % (a.mode, "charge" if agent.foret else "absent", PORT_AGENT, agent.chemin_csv))
    agent.remettre_base()
    try:
        while True:
            debut = time.time()
            try:
                agent.tour()
            except (OSError, ValueError, KeyError) as e:
                print("(tour ignore : %s)" % e)
            time.sleep(max(0.1, 1.0 - (time.time() - debut)))
    except KeyboardInterrupt:
        print("\nArret : remise de la configuration de slices.json")
        agent.dec.mode = "statique"
        agent.remettre_base()
        agent.csv.close()


if __name__ == "__main__":
    main()
