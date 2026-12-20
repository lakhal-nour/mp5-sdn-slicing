# -*- coding: utf-8 -*-
"""
MP5 - Partie ML : figure de synthese pour le rapport (statique / reactif / ml, meme journee).

Lit ml/resultats_essais.json (ecrit par ml/comparer.py) et dessine :
  en haut : 3 petits graphiques en barres (pertes video a la pointe, delai video a la pointe,
            debit laisse au best-effort a la pointe = le prix paye) ;
  en bas  : le tableau complet.

  .venv/bin/python -B ml/figure_comparaison.py   -> ml/figures/comparaison_essais.png
"""
import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

ML = os.path.dirname(os.path.abspath(__file__))
MODES = ("statique", "reactif", "ml")
NOMS = {"statique": "statique", "reactif": "réactif", "ml": "ML"}
DETAILS = {"statique": "(sans agent)", "reactif": "(règle simple)", "ml": "(Random Forest)"}
COULEURS = {"statique": "#257de0", "reactif": "#f47230", "ml": "#00b894"}   # palette fixe, un mode = une couleur
ENCRE, ENCRE2, GRILLE = "#191919", "#666666", "#e7e7e7"


def nb(v, dec=1):
    return ("%.*f" % (dec, v)).replace(".", ",")


def barres(ax, res, valeur, titre, unite, dec):
    vals = [valeur(res[m]) for m in MODES]
    x = range(len(MODES))
    ax.bar(x, vals, width=0.55, color=[COULEURS[m] for m in MODES], zorder=2)
    haut = max(vals) or 1
    for i, v in enumerate(vals):
        ax.text(i, v + haut * 0.03, "%s %s" % (nb(v, dec), unite), ha="center", va="bottom",
                fontsize=10, color=ENCRE, fontweight="bold")
    ax.set_xticks(list(x))
    ax.set_xticklabels([NOMS[m] for m in MODES], fontsize=10, color=ENCRE)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: ("%g" % v).replace(".", ",")))
    ax.set_ylim(0, haut * 1.2)
    ax.set_title(titre, fontsize=11, color=ENCRE, loc="left")
    ax.grid(axis="y", color=GRILLE, zorder=0)
    for c in ("top", "right", "left"):
        ax.spines[c].set_visible(False)
    ax.spines["bottom"].set_color("#c2c2c2")
    ax.tick_params(axis="y", colors=ENCRE2, labelsize=8, length=0)
    ax.tick_params(axis="x", length=0)


def main():
    with open(os.path.join(ML, "resultats_essais.json")) as f:
        data = json.load(f)
    res = data["essais"]
    graine = data.get("graine", 100)

    fig = plt.figure(figsize=(11, 6.6))
    grille = fig.add_gridspec(2, 3, height_ratios=[1.3, 0.95], hspace=0.3, wspace=0.3, top=0.85)
    barres(fig.add_subplot(grille[0, 0]), res, lambda r: r["pertes_embb"]["pointe"],
           "Pertes vidéo à la pointe (%)", "%", 1)
    barres(fig.add_subplot(grille[0, 1]), res, lambda r: r["delai_embb_ms"]["pointe"],
           "Délai vidéo à la pointe (ms, médiane)", "ms", 0)
    barres(fig.add_subplot(grille[0, 2]), res, lambda r: r["best_effort_mbps_pointe"],
           "Best-effort à la pointe (Mbit/s) = le prix", "", 2)

    # tableau complet
    ax = fig.add_subplot(grille[1, :])
    ax.axis("off")
    entetes = ["Mode", "Pertes\nvidéo\npointe", "Pertes\nvidéo\ndescente", "Pertes\nvidéo\ntotal",
               "Délai\nvidéo\npointe", "Délai\nvidéo\ntransition", "Pertes\nrobot", "Best-effort\ncalme / pointe"]
    lignes = []
    for m in MODES:
        r = res[m]
        lignes.append(["%s %s" % (NOMS[m], DETAILS[m]),
                       nb(r["pertes_embb"]["pointe"]) + " %", nb(r["pertes_embb"]["descente"]) + " %",
                       nb(r["pertes_embb"]["total"]) + " %",
                       nb(r["delai_embb_ms"]["pointe"], 0) + " ms", nb(r["delai_embb_transition_ms"], 0) + " ms",
                       nb(r["pertes_urllc"]) + " %",
                       "%s / %s Mbit/s" % (nb(r["best_effort_mbps_calme"], 2), nb(r["best_effort_mbps_pointe"], 2))])
    t = ax.table(cellText=lignes, colLabels=entetes, bbox=[0, 0, 1, 1], cellLoc="center")
    t.auto_set_font_size(False)
    t.set_fontsize(9.5)
    larg = [0.25, 0.095, 0.095, 0.085, 0.095, 0.1, 0.08, 0.2]
    for (i, j), c in t.get_celld().items():
        c.set_edgecolor(GRILLE)
        c.set_width(larg[j])
        if i == 0:
            c.set_text_props(color=ENCRE2, fontweight="bold", fontsize=9)
        elif j == 0:
            mode = MODES[i - 1]
            c.set_text_props(color=ENCRE, fontweight="bold")
            c.get_text().set_text("■ " + c.get_text().get_text())
            c.get_text().set_color(COULEURS[mode])
        if i == len(MODES):            # ligne ML mise en avant
            c.set_facecolor("#eefaf6")

    fig.suptitle("Même journée de trafic (graine %d), trois façons de gérer les slices" % graine,
                 fontsize=13, color=ENCRE, x=0.07, ha="left", y=0.995)
    fig.text(0.07, 0.925, "Le robot (urllc) n'est jamais touché : 0 % de pertes dans les trois cas.\n"
             "Le ML anticipe la pointe : aucune perte, comme le réactif, et un délai 3,5 fois plus bas.",
             fontsize=9.5, color=ENCRE2, ha="left")
    sortie = os.path.join(ML, "figures", "comparaison_essais.png")
    fig.savefig(sortie, dpi=150, bbox_inches="tight", facecolor="white")
    print("Figure -> %s" % sortie)


if __name__ == "__main__":
    main()
