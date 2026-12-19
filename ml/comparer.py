# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 4 : comparer les essais statique / reactif / ml sur la MEME journee.

  python3 -B ml/comparer.py [graine]          (defaut 100)
Lit ml/runs/essai_<mode>/j<graine>/journee.csv et stats.csv, affiche le tableau,
ecrit ml/resultats_essais.json et la figure ml/figures/essais.png (si matplotlib).
"""
import csv
import json
import os
import sys

ML = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ML)
import collecte  # noqa: E402
import trafic  # noqa: E402

MODES = ["statique", "reactif", "ml"]
PHASES = ["calme", "montee", "pointe", "descente"]


def lire_journee(chemin):
    with open(chemin) as f:
        return list(csv.DictReader(f))


def nombre(v):
    return None if v in ("", None) else float(v)


def resume(lignes, stats):
    """Chiffres d'un essai : pertes video par phase et au total, delai video a la pointe,
    pertes du robot, debit moyen du best-effort (au calme et a la pointe)."""
    def pertes(ls, sid):
        env = sum(float(l["demande_embb"]) if sid == "embb" else 0.6 for l in ls)
        rec = sum(float(l["%s_recu" % sid]) for l in ls)
        return round(max(0.0, 100.0 * (env - rec) / env), 1) if env else None

    out = {"pertes_embb": {}, "delai_embb_ms": {}}
    for ph in PHASES:
        ls = [l for l in lignes if l["phase"] == ph]
        out["pertes_embb"][ph] = pertes(ls, "embb")
        out["delai_embb_ms"][ph] = trafic.mediane([nombre(l["embb_delai_ms"]) for l in ls
                                                    if nombre(l["embb_delai_ms"]) is not None])
    out["pertes_embb"]["total"] = pertes(lignes, "embb")
    # Transition : 10 dernieres s de montee + 10 premieres s de pointe (la ou anticiper compte)
    idx = [i for i, l in enumerate(lignes) if l["phase"] == "pointe"]
    if idx:
        t = [nombre(l["embb_delai_ms"]) for l in lignes[max(0, idx[0] - 10):idx[0] + 10]]
        t = [v for v in t if v is not None]
        out["delai_embb_transition_ms"] = trafic.mediane(t)
        out["delai_embb_transition_max_ms"] = max(t) if t else None
    out["pertes_urllc"] = pertes(lignes, "urllc")
    out["delai_urllc_ms"] = trafic.mediane([nombre(l["urllc_delai_ms"]) for l in lignes
                                            if nombre(l["urllc_delai_ms"]) is not None])
    for ph in ("calme", "pointe"):
        idx = [int(l["s"]) for l in lignes if l["phase"] == ph and int(l["s"]) >= 5]
        q4 = [stats[i]["mbps_q4"] for i in idx if i < len(stats)]
        out["best_effort_mbps_" + ph] = round(sum(q4) / len(q4), 2) if q4 else None
    return out


def figure(chemin, donnees):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("(matplotlib absent : pas de figure)")
        return
    couleurs = {"statique": "#d1495b", "reactif": "#f4a259", "ml": "#2a9d8f"}
    fig, (h, b, dl) = plt.subplots(3, 1, figsize=(9, 8.5), sharex=True)
    lignes0 = next(iter(donnees.values()))[0]
    s = [int(l["s"]) for l in lignes0]
    h.plot(s, [collecte.sur_le_fil(float(l["demande_embb"])) for l in lignes0], color="black", lw=2,
           label="demande video (sur le fil)")
    h.axhline(6, color="grey", ls=":", lw=1, label="minimum statique (6)")
    for mode, (lignes, _) in donnees.items():
        h.plot(s, [float(l["embb_recu"]) * 1386 / 1300 for l in lignes], color=couleurs[mode], lw=1.3,
               label="recu (%s)" % mode)
        b.plot(s, [float(l["embb_pertes"]) for l in lignes], color=couleurs[mode], lw=1.3, label=mode)
        dl.plot(s, [nombre(l["embb_delai_ms"]) for l in lignes], color=couleurs[mode], lw=1.3, label=mode)
    h.set_ylabel("Mbit/s")
    h.legend(fontsize=8)
    b.set_ylabel("pertes video (%)")
    b.legend(fontsize=8)
    dl.set_yscale("log")
    dl.set_ylabel("delai video (ms, log)")
    dl.set_xlabel("seconde de la journee")
    dl.legend(fontsize=8)
    h.set_title("Meme journee, trois gestionnaires")
    fig.tight_layout()
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    fig.savefig(chemin, dpi=130)
    plt.close(fig)
    print("Figure -> %s" % chemin)


def main():
    graine = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    donnees, res = {}, {}
    for mode in MODES:
        d = os.path.join(ML, "runs", "essai_%s" % mode, "j%d" % graine)
        try:
            lignes = lire_journee(os.path.join(d, "journee.csv"))
            stats = collecte.lire_stats(os.path.join(d, "stats.csv"))
        except OSError:
            print("(essai %s absent : %s)" % (mode, d))
            continue
        donnees[mode] = (lignes, stats)
        res[mode] = resume(lignes, stats)
    if not res:
        sys.exit("Aucun essai trouve.")

    print("\nJournee %d : video (embb) - pertes %% par phase, delai median a la pointe" % graine)
    print("%-9s %-7s %-7s %-7s %-9s %-7s %-12s %-12s %-10s %s" % (
        "Mode", "calme", "montee", "pointe", "descente", "total", "delai pointe", "delai trans.", "robot",
        "best-effort calme/pointe"))
    print("-" * 110)
    for mode, r in res.items():
        p = r["pertes_embb"]
        print("%-9s %-7s %-7s %-7s %-9s %-7s %-12s %-12s %-10s %s / %s Mbit/s" % (
            mode, p["calme"], p["montee"], p["pointe"], p["descente"], p["total"],
            "%.0f ms" % r["delai_embb_ms"]["pointe"] if r["delai_embb_ms"]["pointe"] else "-",
            "%.0f ms" % r["delai_embb_transition_ms"] if r.get("delai_embb_transition_ms") else "-",
            "%s %%" % r["pertes_urllc"], r["best_effort_mbps_calme"], r["best_effort_mbps_pointe"]))
    with open(os.path.join(ML, "resultats_essais.json"), "w") as f:
        json.dump({"graine": graine, "essais": res}, f, indent=2)
    figure(os.path.join(ML, "figures", "essais.png"), donnees)


if __name__ == "__main__":
    main()
