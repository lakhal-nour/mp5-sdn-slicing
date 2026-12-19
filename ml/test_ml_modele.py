"""Tests de l'etape 3 (ML) sans sudo, sur des journees synthetiques.
Usage : .venv/bin/python -B ml/test_ml_modele.py"""
import os
import random
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import collecte  # noqa: E402
import entrainer  # noqa: E402
import modele  # noqa: E402
import trafic  # noqa: E402

ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


# Entrees du modele
fen = [1, 1, 1, 1, 1, 2, 3, 4, 5, 6]
c = modele.caracteristiques(fen)
check("14 entrees, noms alignes", len(c) == 14 == len(modele.NOMS))
check("pente 2 s = 1, pente 5 s = 1", c[10] == 1 and c[11] == 1)
check("moyenne et ecart", c[12] == 2.5 and c[13] == 5)
try:
    modele.caracteristiques([1, 2])
    check("fenetre trop courte refusee", False)
except ValueError:
    check("fenetre trop courte refusee", True)
check("naive = derniere valeur", modele.prevision_naive(fen) == 6)
check("tendance : 6 + 1 x 5 = 11", modele.prevision_tendance(fen) == 11)
check("tendance jamais negative", modele.prevision_tendance([9, 9, 9, 9, 9, 9, 8, 6, 3, 0]) == 0)

# Journees synthetiques : la "demande estimee" = vraie demande sur le fil + bruit,
# avec 3 s de retard (comme la file qui se remplit)
r = random.Random(1)
exemples = []
for g in range(1, 7):
    prof = trafic.profil_journee(g)
    stats = []
    for s in range(len(prof)):
        v = collecte.sur_le_fil(prof[max(0, s - 3)][1]) + r.gauss(0, 0.1)
        l = {"s": s}
        for q in range(5):
            l["mbps_q%d" % q], l["drops_q%d" % q] = (v if q == 0 else 0.0), 0.0
        stats.append(l)
    for ex in collecte.construire_exemples(stats, prof):
        exemples.append({k: str(v) for k, v in dict({"journee": g}, **ex).items()})

y, phases, jours, preds = entrainer.validation_croisee(exemples)
check("validation croisee : toutes les journees testees", sorted(set(jours)) == list(range(1, 7)))
check("une prevision par exemple et par methode", all(len(p) == len(y) == len(exemples) for p in preds.values()))
res = {m: entrainer.erreurs(y, preds[m], phases) for m in entrainer.METHODES}
check("erreurs calculees pour les 4 phases", all(res["foret"]["mae_" + ph] is not None for ph in entrainer.PHASES))
check("foret meilleure que naive pendant la montee (%.2f < %.2f)"
      % (res["foret"]["mae_montee"], res["naive"]["mae_montee"]),
      res["foret"]["mae_montee"] < res["naive"]["mae_montee"])
check("foret sous-estime moins la montee que naive",
      res["foret"]["sous_estimation_montee"] < res["naive"]["sous_estimation_montee"])
import numpy as np  # noqa: E402
e = entrainer.erreurs(np.array([1.0, 2.0]), np.array([0.0, 3.0]), np.array(["montee", "calme"]))
check("MAE = 1 ; sous-estimation montee = 1", e["mae"] == 1 and e["sous_estimation_montee"] == 1
      and e["mae_pointe"] is None)

print("\n%d OK, %d ECHEC" % (ok, fail))
sys.exit(1 if fail else 0)
