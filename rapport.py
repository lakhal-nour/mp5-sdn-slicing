#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MP5 - Compare les tests avec et sans slicing, verifie les objectifs
et genere automatiquement rapport.md.

Lit resultats_avec.json et resultats_sans.json (ecrits par topo.py).
Code de sortie : 0 si toutes les verifications passent, 1 sinon.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SLICES = ["Video", "IoT", "Best-effort"]


def charger(etiquette):
    try:
        with open(os.path.join(HERE, "resultats_%s.json" % etiquette)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def valeur(res, nom, champ):
    s = res["slices"].get(nom) if res else None
    return None if s is None else s[champ]


def fmt(v, unite):
    return "-" if v is None else ("%.2f %s" % (v, unite)).replace(".", ",")


def main():
    avec, sans = charger("avec"), charger("sans")
    if avec is None or sans is None:
        print("!!! Il manque resultats_avec.json ou resultats_sans.json")
        return 1

    # ---- Tableau de comparaison ----
    tableau = ["| Slice | Recu avec | Recu sans | Pertes avec | Pertes sans | Gigue avec | Gigue sans |",
               "| --- | --- | --- | --- | --- | --- | --- |"]
    console = ["%-12s %-11s %-11s %-12s %-12s" % ("Slice", "Recu avec", "Recu sans", "Pertes avec", "Pertes sans"),
               "-" * 60]
    for nom in SLICES:
        ra, rs = valeur(avec, nom, "recu"), valeur(sans, nom, "recu")
        pa, ps = valeur(avec, nom, "pertes"), valeur(sans, nom, "pertes")
        ga, gs = valeur(avec, nom, "gigue"), valeur(sans, nom, "gigue")
        tableau.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            nom, fmt(ra, "Mbit/s"), fmt(rs, "Mbit/s"), fmt(pa, "%"), fmt(ps, "%"), fmt(ga, "ms"), fmt(gs, "ms")))
        console.append("%-12s %-11s %-11s %-12s %-12s" % (
            nom, fmt(ra, ""), fmt(rs, ""), fmt(pa, "%"), fmt(ps, "%")))

    # ---- Verifications automatiques ----
    def ok(condition):
        return condition is True

    va_r, va_p = valeur(avec, "Video", "recu"), valeur(avec, "Video", "pertes")
    ia_p = valeur(avec, "IoT", "pertes")
    vs_p = valeur(sans, "Video", "pertes")
    ba_r = valeur(avec, "Best-effort", "recu")
    checks = [
        ("Connectivite complete (pingall, test avec)", ok(avec.get("ping_pertes") == 0)),
        ("Connectivite complete (pingall, test sans)", ok(sans.get("ping_pertes") == 0)),
        ("Video avec slicing : au moins 5,4 Mbit/s (90 % de 6)", ok(va_r is not None and va_r >= 5.4)),
        ("Video avec slicing : moins de 1 % de pertes", ok(va_p is not None and va_p < 1)),
        ("IoT avec slicing : moins de 1 % de pertes", ok(ia_p is not None and ia_p < 1)),
        ("Best-effort avec slicing : sous son plafond de 3 Mbit/s", ok(ba_r is not None and ba_r <= 3.1)),
        ("Le slicing reduit les pertes de la video", ok(va_p is not None and vs_p is not None and va_p < vs_p)),
    ]
    reussis = sum(1 for _, r in checks if r)

    # ---- Affichage ----
    print("\n".join(console))
    print()
    for texte, r in checks:
        print("[%s] %s" % ("OK " if r else "ECHEC", texte))
    print("\n%d/%d verifications reussies" % (reussis, len(checks)))

    # ---- rapport.md ----
    md = ["# MP5 - Rapport de test automatique", "",
          "Genere le %s par `run_demo.sh`." % time.strftime("%Y-%m-%d a %H:%M"), "",
          "Scenario : video 6 Mbit/s, IoT 0,5 Mbit/s et best-effort 20 Mbit/s en meme temps, "
          "pendant 15 s, sur un lien de 10 Mbit/s.", "",
          "Test avec slicing : %s. Test sans slicing : %s." % (avec["date"], sans["date"]), "",
          "## Comparaison", ""] + tableau + ["", "## Verifications", ""]
    md += ["- [%s] %s" % ("x" if r else " ", t) for t, r in checks]
    md += ["", "**%d/%d verifications reussies.**" % (reussis, len(checks)), "",
           "Journaux detailles : dossier `logs/`."]
    with open(os.path.join(HERE, "rapport.md"), "w") as f:
        f.write("\n".join(md) + "\n")

    return 0 if reussis == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
