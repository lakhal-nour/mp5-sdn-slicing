# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 2 : collecte des donnees.

Pendant une journee, un fil d'execution lit GET /stats de Ryu chaque seconde et garde
les points (debit sur le fil et rejets de chaque file du goulot). C'est exactement ce
que l'agent verra plus tard : le modele ne s'entraine que sur ce qu'il pourra observer.

Ensuite construire_exemples() fabrique les exemples d'apprentissage :
  entree  = les FENETRE dernieres secondes de la demande estimee de la video
            (debit envoye par la file + paquets rejetes, convertis en Mbit/s) ;
  cible   = la vraie demande sur le fil HORIZON secondes plus tard (connue par le profil).

  python3 -B ml/collecte.py ml/runs/collecte   -> ml/runs/collecte/exemples.csv

Bibliotheque standard uniquement.
"""
import csv
import glob
import json
import os
import sys
import threading
import time
import urllib.request

ML = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ML)
import trafic  # noqa: E402

URL_STATS = "http://127.0.0.1:8080/stats"
FILES = 5                    # q0 embb, q1 urllc, q2 mmtc, q3 control, q4 best-effort
FENETRE = 10                 # secondes d'historique vues par le modele
HORIZON = 5                  # on predit la demande 5 s plus tard
SURCOUT_GTP = 86             # comme lancer_5g.SURCOUT_GTP
TAILLE_EMBB = 1300
OCTETS_FIL_EMBB = TAILLE_EMBB + SURCOUT_GTP


class Collecteur(threading.Thread):
    """Lit /stats chaque seconde et garde tous les points de l'historique de Ryu."""

    def __init__(self, url=URL_STATS, periode=1.0):
        super().__init__(daemon=True)
        self.url, self.periode = url, periode
        self.points = {}             # t -> point
        self.erreurs = 0
        self._fin = threading.Event()

    def run(self):
        while not self._fin.is_set():
            try:
                with urllib.request.urlopen(self.url, timeout=2) as r:
                    for p in json.loads(r.read().decode("utf-8")).get("history", []):
                        self.points[p["t"]] = p
            except (OSError, ValueError):
                self.erreurs += 1
            self._fin.wait(self.periode)

    def arreter(self):
        self._fin.set()
        self.join(timeout=5)


# ----------------------------------------------------------------------
# Fonctions pures (testees par ml/test_ml_collecte.py)
# ----------------------------------------------------------------------
def par_seconde(points, t0, duree):
    """Points de /stats -> une ligne par seconde s (0..duree-1) depuis t0 :
    {s, mbps_q0..q4, drops_q0..q4, entree_q0..q4}. Plusieurs points dans la meme seconde : moyenne.
    Seconde sans point : valeurs reprises de la seconde precedente (ou 0)."""
    cases = {}
    for p in points:
        s = int(p["t"] - t0)
        if 0 <= s < duree:
            cases.setdefault(s, []).append(p)
    lignes, prec = [], None
    for s in range(duree):
        ps = cases.get(s)
        if ps:
            l = {"s": s}
            for q in range(FILES):
                for cle in ("mbps", "drops"):
                    vals = [float(p[cle].get(str(q), p[cle].get(q, 0)) or 0) for p in ps]
                    l["%s_q%d" % (cle, q)] = round(sum(vals) / len(vals), 3)
                # demande mesuree avant le goulot (entree de s4) : "" si Ryu ne l'a pas donnee
                vals = [float(p["demand"].get(str(q), p["demand"].get(q)))
                        for p in ps if p.get("demand") and p["demand"].get(str(q), p["demand"].get(q)) is not None]
                l["entree_q%d" % q] = round(sum(vals) / len(vals), 3) if vals else ""
        else:
            l = dict(prec) if prec else dict({"s": s}, **{"%s_q%d" % (c, q): 0.0
                                                         for q in range(FILES) for c in ("mbps", "drops")},
                                             **{"entree_q%d" % q: "" for q in range(FILES)})
            l["s"] = s
        lignes.append(l)
        prec = l
    return lignes


def demande_estimee(ligne, q=0, octets=OCTETS_FIL_EMBB):
    """Ce que la slice a voulu envoyer sur le fil (Mbit/s).
    Mesure a l'entree de s4 (avant le goulot) si elle existe ; sinon, comme avant :
    debit sorti de la file + paquets rejetes (mais les paquets qui ATTENDENT dans la file
    n'y sont pas : pendant une montee, cette ancienne mesure voit moins que la vraie demande)."""
    entree = ligne.get("entree_q%d" % q)
    if entree not in (None, ""):
        return float(entree)
    return ligne["mbps_q%d" % q] + ligne["drops_q%d" % q] * octets * 8 / 1e6


def sur_le_fil(mbps, taille=TAILLE_EMBB):
    return mbps * (taille + SURCOUT_GTP) / taille


def construire_exemples(stats, profil, fenetre=FENETRE, horizon=HORIZON):
    """stats : lignes par_seconde ; profil : [(s, mbps utiles, phase)].
    -> [dict(s, phase_cible, x0..x{fenetre-1}, actuel, cible)] ; x0 = la plus ancienne seconde."""
    est = [demande_estimee(l) for l in stats]
    vrai = [sur_le_fil(m) for _, m, _ in profil]
    out = []
    for t in range(fenetre - 1, min(len(est), len(vrai)) - horizon):
        ex = {"s": t, "phase_cible": profil[t + horizon][2]}
        for i in range(fenetre):
            ex["x%d" % i] = round(est[t - fenetre + 1 + i], 3)
        ex["actuel"] = round(vrai[t], 3)
        ex["cible"] = round(vrai[t + horizon], 3)
        out.append(ex)
    return out


# ----------------------------------------------------------------------
# Fichiers
# ----------------------------------------------------------------------
def ecrire_csv(chemin, lignes):
    if not lignes:
        return
    with open(chemin, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)


def lire_stats(chemin):
    with open(chemin) as f:
        return [{k: (int(v) if k == "s" else ("" if v == "" else float(v))) for k, v in r.items()}
                for r in csv.DictReader(f)]


def exemples_du_dossier(base):
    """Tous les exemples des journees de base/j*/ (stats.csv + profil_embb.csv)."""
    tous = []
    for d in sorted(glob.glob(os.path.join(base, "j*"))):
        st, pr = os.path.join(d, "stats.csv"), os.path.join(d, "profil_embb.csv")
        if not (os.path.exists(st) and os.path.exists(pr)):
            continue
        graine = int(os.path.basename(d)[1:])
        for ex in construire_exemples(lire_stats(st), trafic.lire_profil(pr)):
            tous.append(dict({"journee": graine}, **ex))
    return tous


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ML, "runs", "collecte")
    exemples = exemples_du_dossier(base)
    if not exemples:
        sys.exit("Aucune journee avec stats.csv dans %s" % base)
    sortie = os.path.join(ML, "donnees", "exemples_%s.csv" % os.path.basename(base.rstrip("/")))
    os.makedirs(os.path.dirname(sortie), exist_ok=True)
    ecrire_csv(sortie, exemples)
    print("%d exemples (%d journees) -> %s"
          % (len(exemples), len({e["journee"] for e in exemples}), sortie))


if __name__ == "__main__":
    main()
