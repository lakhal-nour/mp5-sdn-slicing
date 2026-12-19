# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 1 : jouer une ou plusieurs "journees" dans Mininet (5G lancee).

Appele par topo.py :  sudo python3 topo.py ml5g <etiquette> [nb_journees] [graine]
Pour chaque journee (graine, graine+1, ...) :
  - embb  : video a profil variable (ml/trafic.py, srv -> telephone, paquets de 1300 o)
  - urllc : robot, 0,6 Mbit/s constant (ml/trafic.py, paquets de 200 o)
  - mmtc  : 20 capteurs x 20 kbit/s (iperf3, comme la mesure 5G)
  - best-effort : 20 Mbit/s depuis hbe (iperf3) : le "voisin genant"
Resultats dans ml/runs/<etiquette>/j<graine>/ : profil.csv, envoyes/recus par slice,
journee.csv (fusion seconde par seconde), stats.csv (GET /stats de Ryu, seconde par
seconde : ce que l'agent verra) ; resume des pertes par phase a l'ecran.
"""
import csv
import os
import sys
import time

from mininet.log import info

ML = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ML)
import trafic  # noqa: E402
import collecte  # noqa: E402

RUNS = os.path.join(ML, "runs")
TRAFIC = os.path.join(ML, "trafic.py")

# slice -> (port UDP, taille des paquets utiles) ; debits : profil (embb) ou constant (urllc)
FLUX_ML = {"embb": (6004, 1300), "urllc": (6005, 200)}
URLLC_MBPS = 0.6
PAUSE = 8              # secondes entre deux journees (les files se vident)


def flux_iperf(ue_ips):
    """Flux constants restants (mmtc + best-effort), repris de la mesure 5G."""
    import lancer_5g
    return [f for f in lancer_5g.scenario(ue_ips) if f["groupe"] in ("mmtc", "best-effort")]


def jouer(net, ue_ips, dossier, graine, duree=trafic.DUREE_JOURNEE):
    os.makedirs(dossier, exist_ok=True)
    ran, srv = net.get("ran"), net.get("srv")
    prof = trafic.profil_journee(graine, duree)
    profils = {"embb": prof, "urllc": trafic.profil_constant(URLLC_MBPS, duree)}
    for sid, p in profils.items():
        trafic.ecrire_profil(os.path.join(dossier, "profil_%s.csv" % sid), p)

    # recepteurs (ran) puis serveurs iperf3
    for sid, (port, _) in FLUX_ML.items():
        ran.cmd("python3 -B %s recevoir --ip %s --port %d --duree %d --sortie %s/recus_%s.csv &"
                % (TRAFIC, ue_ips[sid][0], port, duree + 6, dossier, sid))
    autres = flux_iperf(ue_ips)
    for f in autres:
        ran.cmd("iperf3 -s -B %s -p %d -1 > /dev/null 2>&1 &" % (f["dst"], f["port"]))
    time.sleep(2)

    # collecte de /stats (Ryu) pendant toute la journee, puis emetteurs : tous en meme temps
    col = collecte.Collecteur()
    col.start()
    t_debut = time.time()
    for f in autres:
        net.get(f["client"]).cmd("iperf3 -c %s -p %d %s -t %d > /dev/null 2>&1 &"
                                 % (f["dst"], f["port"], f["opts"], duree))
    for sid, (port, taille) in FLUX_ML.items():
        srv.cmd("python3 -B %s emettre --dst %s --port %d --profil %s/profil_%s.csv --taille %d "
                "--sortie %s/envoyes_%s.csv &"
                % (TRAFIC, ue_ips[sid][0], port, dossier, sid, taille, dossier, sid))

    p = trafic.tirer_journee(graine, duree)
    info("*** Journee graine %d : video %.1f -> %.1f Mbit/s (montee a t=%d s), %d s\n"
         % (graine, p["calme"], p["pointe"], p["debut_montee"], duree))
    t0 = time.time()
    while time.time() < t0 + duree + 7:
        time.sleep(10)
        info("    t = %d s\n" % min(duree, time.time() - t0))
    for h in ("ran", "srv", "hbe"):
        net.get(h).cmd("pkill iperf3")
    col.arreter()
    stats = collecte.par_seconde(col.points.values(), t_debut, duree)
    collecte.ecrire_csv(os.path.join(dossier, "stats.csv"), stats)
    if not col.points:
        info("!!! Aucune statistique lue sur %s (Ryu lance ?)\n" % collecte.URL_STATS)

    resultats = {}
    for sid, (_, taille) in FLUX_ML.items():
        try:
            env = trafic.lire_envoyes(os.path.join(dossier, "envoyes_%s.csv" % sid))
            rec = trafic.lire_recus(os.path.join(dossier, "recus_%s.csv" % sid))
        except (OSError, KeyError, ValueError) as e:
            info("!!! %s : fichiers manquants (%s)\n" % (sid, e))
            continue
        resultats[sid] = trafic.fusionner(profils[sid], env, rec, taille)
    if "embb" in resultats:
        ecrire_journee(os.path.join(dossier, "journee.csv"), resultats)
    afficher(graine, resultats)
    return resultats


def ecrire_journee(chemin, resultats):
    """Une ligne par seconde : phase et demande de la video, puis recu/pertes/delai par slice."""
    sids = sorted(resultats)
    with open(chemin, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["s", "phase", "demande_embb"]
                   + ["%s_%s" % (sid, c) for sid in sids for c in ("recu", "pertes", "delai_ms")])
        for i, l in enumerate(resultats["embb"]):
            ligne = [l["s"], l["phase"], l["demande"]]
            for sid in sids:
                x = resultats[sid][i]
                ligne += [x["recu"], x["pertes"], "" if x["delai_ms"] is None else x["delai_ms"]]
            w.writerow(ligne)


def afficher(graine, resultats):
    lignes = ["", "Journee graine %d : pertes (%%) et delai median (ms) par phase" % graine,
              "%-8s %-10s %-10s %-10s %-10s" % ("Slice", "calme", "montee", "pointe", "descente"),
              "-" * 52]
    for sid, ls in sorted(resultats.items()):
        r = trafic.resume_par_phase(ls)
        if sid == "urllc":          # profil constant : on decoupe selon les phases de la video
            r = trafic.resume_par_phase([dict(x, phase=e["phase"])
                                         for x, e in zip(ls, resultats.get("embb", ls))])
        cases = []
        for ph in ("calme", "montee", "pointe", "descente"):
            if ph in r:
                pertes, delai = r[ph]
                cases.append("%.1f/%s" % (pertes, "-" if delai is None else "%.0f" % delai))
            else:
                cases.append("-")
        lignes.append("%-8s %-10s %-10s %-10s %-10s" % tuple([sid] + cases))
    print("\n".join(lignes) + "\n")


def lancer(net, ue_ips, etiquette, nb=1, graine=1):
    manquants = [sid for sid in FLUX_ML if not ue_ips.get(sid)]
    if manquants:
        info("!!! UE absents pour : %s\n" % ", ".join(manquants))
        return
    base = os.path.join(RUNS, etiquette)
    for k in range(nb):
        jouer(net, ue_ips, os.path.join(base, "j%d" % (graine + k)), graine + k)
        if k < nb - 1:
            time.sleep(PAUSE)
    info("*** Resultats dans %s\n" % base)
