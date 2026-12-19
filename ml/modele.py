# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 3 : les methodes de prevision comparees.

Toutes recoivent la meme chose : les 10 dernieres secondes de la demande estimee
de la video (x0 = la plus ancienne, x9 = maintenant) et predisent la demande
sur le fil 5 s plus tard.

  naive      : "rien ne change"            -> x9
  tendance   : prolonge la pente des 4 dernieres secondes (une droite)
  lineaire   : regression lineaire apprise (scikit-learn)
  foret      : Random Forest (scikit-learn), avec quelques indicateurs en plus

Le meme calcul des entrees sert a l'entrainement et a l'agent (pas d'ecart entre les deux).
"""
FENETRE = 10
HORIZON = 5

NOMS = (["t-%d" % (FENETRE - 1 - i) if i < FENETRE - 1 else "t (maintenant)" for i in range(FENETRE)]
        + ["pente 2 s", "pente 5 s", "moyenne 10 s", "ecart max-min"])


def caracteristiques(fen):
    """fen = liste des FENETRE dernieres demandes estimees (Mbit/s) -> liste d'entrees du modele."""
    if len(fen) != FENETRE:
        raise ValueError("il faut %d valeurs" % FENETRE)
    x = list(fen)
    return x + [
        (x[-1] - x[-3]) / 2,
        (x[-1] - x[-6]) / 5,
        sum(x) / len(x),
        max(x) - min(x),
    ]


def prevision_naive(fen):
    return fen[-1]


def prevision_tendance(fen, horizon=HORIZON):
    pente = (fen[-1] - fen[-5]) / 4
    return max(0.0, fen[-1] + pente * horizon)


def fenetre_de(ex):
    """Ligne d'exemple (dict x0..x9) -> liste."""
    return [float(ex["x%d" % i]) for i in range(FENETRE)]
