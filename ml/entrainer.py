# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 3 : entrainer et comparer les modeles de prevision.

  python3 ml/entrainer.py [ml/donnees/exemples_collecte.csv]

1. Validation croisee "une journee de cote" : on entraine sur toutes les journees sauf une,
   on teste sur celle-la (jamais vue), et on recommence pour chaque journee.
   -> erreur moyenne (MAE, Mbit/s) de chaque methode, au total et par phase.
   L'erreur qui compte le plus : la SOUS-estimation pendant la montee (elle donne des pertes).
2. Modele final (Random Forest) entraine sur toutes les journees -> ml/modele_foret.pkl.
3. Resultats -> ml/resultats_modele.json ; figures -> ml/figures/ (si matplotlib est la).
"""
import csv
import json
import os
import pickle
import sys

import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression

ML = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ML)
import modele  # noqa: E402

METHODES = ["naive", "tendance", "lineaire", "foret"]
PHASES = ["calme", "montee", "pointe", "descente"]
GRAINE = 0


def lire_exemples(chemin):
    with open(chemin) as f:
        return list(csv.DictReader(f))


def matrices(exemples):
    X = np.array([modele.caracteristiques(modele.fenetre_de(e)) for e in exemples])
    y = np.array([float(e["cible"]) for e in exemples])
    return X, y


def nouvelle_foret():
    return RandomForestRegressor(n_estimators=200, max_depth=10, min_samples_leaf=3,
                                 random_state=GRAINE, n_jobs=-1)


def predire_tout(train, test):
    """Predictions des 4 methodes sur 'test', apprises sur 'train'."""
    Xtr, ytr = matrices(train)
    Xte, _ = matrices(test)
    fen = [modele.fenetre_de(e) for e in test]
    lin = LinearRegression().fit(Xtr, ytr)
    foret = nouvelle_foret().fit(Xtr, ytr)
    return {
        "naive": np.array([modele.prevision_naive(f) for f in fen]),
        "tendance": np.array([modele.prevision_tendance(f) for f in fen]),
        "lineaire": lin.predict(Xte),
        "foret": foret.predict(Xte),
    }


def erreurs(y, pred, phases):
    """MAE totale, MAE par phase, et sous-estimation moyenne pendant la montee."""
    e = pred - y
    out = {"mae": float(np.mean(np.abs(e)))}
    for ph in PHASES:
        m = phases == ph
        out["mae_" + ph] = float(np.mean(np.abs(e[m]))) if m.any() else None
    m = phases == "montee"
    out["sous_estimation_montee"] = float(np.mean(np.clip(-e[m], 0, None))) if m.any() else None
    return out


def validation_croisee(exemples):
    journees = sorted({int(e["journee"]) for e in exemples})
    y_tout, ph_tout, pred_tout, jour_tout = [], [], {m: [] for m in METHODES}, []
    for j in journees:
        train = [e for e in exemples if int(e["journee"]) != j]
        test = [e for e in exemples if int(e["journee"]) == j]
        p = predire_tout(train, test)
        for m in METHODES:
            pred_tout[m].append(p[m])
        y_tout.append(matrices(test)[1])
        ph_tout += [e["phase_cible"] for e in test]
        jour_tout += [j] * len(test)
    y = np.concatenate(y_tout)
    phases = np.array(ph_tout)
    preds = {m: np.concatenate(v) for m, v in pred_tout.items()}
    return y, phases, np.array(jour_tout), preds


def figures(dossier, exemples, y, phases, jours, preds, res, importances):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("(matplotlib absent : pas de figures)")
        return
    os.makedirs(dossier, exist_ok=True)
    couleurs = {"naive": "#9aa0a6", "tendance": "#f4a259", "lineaire": "#5b8def", "foret": "#2a9d8f"}

    # 1. Une journee de test : prevision vs reel
    j = sorted(set(jours))[-1]
    m = jours == j
    s = np.array([int(e["s"]) for e in exemples if int(e["journee"]) == j]) + modele.HORIZON
    plt.figure(figsize=(9, 4))
    plt.plot(s, y[m], color="black", lw=2, label="vraie demande (t+5 s)")
    for meth in ("naive", "foret"):
        plt.plot(s, preds[meth][m], color=couleurs[meth], lw=1.5,
                 ls="--" if meth == "naive" else "-", label="prevision " + meth)
    plt.axhline(6, color="red", lw=1, ls=":", label="minimum statique embb (6)")
    plt.xlabel("seconde de la journee")
    plt.ylabel("Mbit/s sur le fil")
    plt.title("Journee %d (jamais vue a l'entrainement)" % j)
    plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(dossier, "prevision_journee.png"), dpi=130)
    plt.close()

    # 2. Erreur par phase et par methode
    plt.figure(figsize=(8, 4))
    largeur = 0.2
    for k, meth in enumerate(METHODES):
        vals = [res[meth]["mae_" + ph] or 0 for ph in PHASES]
        plt.bar(np.arange(len(PHASES)) + (k - 1.5) * largeur, vals, largeur,
                color=couleurs[meth], label=meth)
    plt.xticks(range(len(PHASES)), PHASES)
    plt.ylabel("erreur moyenne (Mbit/s)")
    plt.title("Erreur de prevision a 5 s (validation croisee par journee)")
    plt.legend()
    plt.tight_layout()
    plt.savefig(os.path.join(dossier, "erreur_par_phase.png"), dpi=130)
    plt.close()

    # 3. Importance des entrees de la Random Forest
    ordre = np.argsort(importances)
    plt.figure(figsize=(7, 4.5))
    plt.barh([modele.NOMS[i] for i in ordre], importances[ordre], color=couleurs["foret"])
    plt.xlabel("importance")
    plt.title("Ce qui guide la Random Forest")
    plt.tight_layout()
    plt.savefig(os.path.join(dossier, "importance.png"), dpi=130)
    plt.close()
    print("Figures -> %s" % dossier)


def main():
    chemin = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ML, "donnees", "exemples_collecte.csv")
    exemples = lire_exemples(chemin)
    nj = len({e["journee"] for e in exemples})
    print("%d exemples, %d journees (%s)" % (len(exemples), nj, chemin))
    if nj < 3:
        sys.exit("Il faut au moins 3 journees.")

    y, phases, jours, preds = validation_croisee(exemples)
    res = {m: erreurs(y, preds[m], phases) for m in METHODES}

    print("\nErreur moyenne de la prevision a %d s (Mbit/s), validation croisee par journee"
          % modele.HORIZON)
    print("%-10s %-7s %-7s %-7s %-7s %-9s %s" % ("Methode", "total", "calme", "montee", "pointe",
                                                 "descente", "sous-estim. montee"))
    print("-" * 70)
    for m in METHODES:
        r = res[m]
        print("%-10s %-7.2f %-7.2f %-7.2f %-7.2f %-9.2f %.2f"
              % (m, r["mae"], r["mae_calme"], r["mae_montee"], r["mae_pointe"], r["mae_descente"],
                 r["sous_estimation_montee"]))

    # Modele final sur toutes les journees
    X, yall = matrices(exemples)
    foret = nouvelle_foret().fit(X, yall)
    with open(os.path.join(ML, "modele_foret.pkl"), "wb") as f:
        pickle.dump({"modele": foret, "noms": modele.NOMS, "fenetre": modele.FENETRE,
                     "horizon": modele.HORIZON}, f)
    imp = foret.feature_importances_
    print("\nCe qui guide la Random Forest :")
    for i in np.argsort(imp)[::-1][:5]:
        print("  %-16s %4.0f %%" % (modele.NOMS[i], 100 * imp[i]))

    with open(os.path.join(ML, "resultats_modele.json"), "w") as f:
        json.dump({"exemples": len(exemples), "journees": nj, "horizon_s": modele.HORIZON,
                   "erreurs": res,
                   "importance": {modele.NOMS[i]: round(float(imp[i]), 4) for i in range(len(imp))}},
                  f, indent=2)
    figures(os.path.join(ML, "figures"), exemples, y, phases, jours, preds, res, imp)
    print("Modele -> ml/modele_foret.pkl ; resultats -> ml/resultats_modele.json")


if __name__ == "__main__":
    main()
