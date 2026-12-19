# -*- coding: utf-8 -*-
"""
MP5 - Partie ML, etape 1 : generateur de trafic a profil variable.

Une "journee" accelere (180 s par defaut) : la video (embb) est calme, monte,
reste a sa pointe, redescend. Chaque journee est tiree au hasard a partir d'une
graine : meme graine = exactement le meme trafic (pour rejouer les essais
statique / reactif / ML a l'identique) ; graines differentes = journees
differentes (pour entrainer le modele sans qu'il apprenne une seule courbe par coeur).

Deux programmes, lances dans les hotes Mininet par ml/journee.py :
  emetteur  (dans srv) : envoie des paquets UDP au debit du profil, seconde par seconde ;
  recepteur (dans ran) : compte, par seconde d'emission, les paquets recus et leur delai.
Chaque paquet porte son numero, sa seconde d'emission et son heure d'envoi : on obtient
pertes ET latence pour CHAQUE seconde (iperf3 ne donne qu'un total a la fin).

  python3 ml/trafic.py emettre  --dst IP --port P (--profil f.csv | --const MBPS --duree S)
                                [--taille 1300] --sortie envoyes.csv
  python3 ml/trafic.py recevoir --ip IP --port P --duree S --sortie recus.csv

Bibliotheque standard uniquement.
"""
import argparse
import csv
import random
import socket
import struct
import time

DUREE_JOURNEE = 180
EN_TETE = struct.Struct("!IId")     # numero de paquet, seconde d'emission, heure d'envoi
TAILLE_MIN = EN_TETE.size


# ----------------------------------------------------------------------
# Profils (fonctions pures, testees par ml/test_ml_trafic.py)
# ----------------------------------------------------------------------
def tirer_journee(graine, duree=DUREE_JOURNEE):
    """Parametres d'une journee : debits (Mbit/s utiles) et instants des phases (s)."""
    r = random.Random(graine)
    p = {
        "graine": graine,
        "duree": duree,
        "calme": round(r.uniform(1.5, 2.5), 2),      # debit hors pointe
        "pointe": round(r.uniform(7.0, 8.5), 2),     # debit de pointe (> minimum 6)
        "debut_montee": r.randint(25, 45),
        "montee": r.randint(20, 35),                 # duree de la montee
        "plateau": r.randint(35, 55),
        "descente": r.randint(20, 30),
    }
    # la journee doit finir au calme : on raccourcit le plateau si besoin
    fin = p["debut_montee"] + p["montee"] + p["plateau"] + p["descente"]
    if fin > duree - 10:
        p["plateau"] = max(10, p["plateau"] - (fin - (duree - 10)))
    return p


def phase(p, s):
    """Nom de la phase a la seconde s : calme, montee, pointe, descente."""
    a = p["debut_montee"]
    b = a + p["montee"]
    c = b + p["plateau"]
    d = c + p["descente"]
    if s < a or s >= d:
        return "calme"
    if s < b:
        return "montee"
    if s < c:
        return "pointe"
    return "descente"


def profil_journee(graine, duree=DUREE_JOURNEE, bruit=0.25):
    """Liste de (seconde, debit Mbit/s, phase) pour la video embb.
    Montee et descente en douceur (cosinus), plus un petit bruit lisse."""
    import math
    p = tirer_journee(graine, duree)
    r = random.Random(graine * 7919 + 1)
    a = p["debut_montee"]
    b = a + p["montee"]
    c = b + p["plateau"]
    d = c + p["descente"]
    out, b_lisse = [], 0.0
    for s in range(duree):
        if s < a or s >= d:
            base = p["calme"]
        elif s < b:
            x = (s - a) / p["montee"]
            base = p["calme"] + (p["pointe"] - p["calme"]) * (1 - math.cos(math.pi * x)) / 2
        elif s < c:
            base = p["pointe"]
        else:
            x = (s - c) / p["descente"]
            base = p["pointe"] - (p["pointe"] - p["calme"]) * (1 - math.cos(math.pi * x)) / 2
        b_lisse = 0.7 * b_lisse + 0.3 * r.gauss(0, bruit)
        out.append((s, round(max(0.2, base + b_lisse), 3), phase(p, s)))
    return out


def profil_constant(mbps, duree):
    return [(s, mbps, "constant") for s in range(duree)]


def ecrire_profil(chemin, profil):
    with open(chemin, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["s", "mbps", "phase"])
        w.writerows(profil)


def lire_profil(chemin):
    with open(chemin) as f:
        return [(int(r["s"]), float(r["mbps"]), r["phase"]) for r in csv.DictReader(f)]


def paquets_par_seconde(mbps, taille):
    """Nombre de paquets UDP (charge utile 'taille' octets) pour un debit utile donne."""
    return int(round(mbps * 1e6 / 8 / taille))


def coder(numero, seconde, heure, taille):
    return EN_TETE.pack(numero, seconde, heure) + b"\0" * (taille - EN_TETE.size)


def decoder(donnees):
    """-> (numero, seconde, heure d'envoi) ou None si le paquet est trop court."""
    if len(donnees) < EN_TETE.size:
        return None
    return EN_TETE.unpack_from(donnees)


def mediane(valeurs):
    v = sorted(valeurs)
    if not v:
        return None
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2


def fusionner(profil, envoyes, recus, taille):
    """Assemble les trois fichiers d'une journee, seconde par seconde.
    profil : [(s, mbps, phase)] ; envoyes : {s: paquets} ; recus : {s: (paquets, delai_med_ms)}.
    -> [dict(s, phase, demande, envoye, recu, pertes, delai_ms)] (Mbit/s utiles, % de pertes)."""
    lignes = []
    for s, mbps, ph in profil:
        n_env = envoyes.get(s, 0)
        n_rec, delai = recus.get(s, (0, None))
        n_rec = min(n_rec, n_env)
        lignes.append({
            "s": s, "phase": ph, "demande": mbps,
            "envoye": round(n_env * taille * 8 / 1e6, 3),
            "recu": round(n_rec * taille * 8 / 1e6, 3),
            "pertes": round(100.0 * (n_env - n_rec) / n_env, 1) if n_env else 0.0,
            "delai_ms": None if delai is None else round(delai, 1),
        })
    return lignes


def resume_par_phase(lignes):
    """{phase: (pertes % moyennes ponderees, delai median ms)} sur une journee fusionnee."""
    groupes = {}
    for l in lignes:
        groupes.setdefault(l["phase"], []).append(l)
    out = {}
    for ph, ls in groupes.items():
        env = sum(l["envoye"] for l in ls)
        rec = sum(l["recu"] for l in ls)
        delais = [l["delai_ms"] for l in ls if l["delai_ms"] is not None]
        out[ph] = (round(100.0 * (env - rec) / env, 1) if env else 0.0, mediane(delais))
    return out


# ----------------------------------------------------------------------
# Emetteur / recepteur (lances dans les hotes Mininet)
# ----------------------------------------------------------------------
def emettre(dst, port, profil, taille, sortie):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    envoyes = {}
    numero = 0
    debut = time.time()
    for s, mbps, _ in profil:
        n = paquets_par_seconde(mbps, taille)
        ok = 0
        for k in range(n):
            cible = debut + s + k / n          # paquets repartis sur la seconde
            attente = cible - time.time()
            if attente > 0:
                time.sleep(attente)
            try:
                sock.sendto(coder(numero, s, time.time(), taille), (dst, port))
                ok += 1
            except OSError:
                pass                            # tampon d'envoi plein : paquet non envoye
            numero += 1
        envoyes[s] = ok
        attente = debut + s + 1 - time.time()
        if attente > 0:
            time.sleep(attente)
    with open(sortie, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["s", "envoyes"])
        w.writerows(sorted(envoyes.items()))


def recevoir(ip, port, duree, sortie):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    sock.bind((ip, port))
    sock.settimeout(1.0)
    recus, delais = {}, {}
    fin = time.time() + duree
    while time.time() < fin:
        try:
            donnees = sock.recv(65535)
        except socket.timeout:
            continue
        maintenant = time.time()
        p = decoder(donnees)
        if p is None:
            continue
        _, s, heure = p
        recus[s] = recus.get(s, 0) + 1
        delais.setdefault(s, []).append((maintenant - heure) * 1000)
    with open(sortie, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["s", "recus", "delai_med_ms"])
        for s in sorted(recus):
            w.writerow([s, recus[s], round(mediane(delais[s]), 2)])


def lire_envoyes(chemin):
    with open(chemin) as f:
        return {int(r["s"]): int(r["envoyes"]) for r in csv.DictReader(f)}


def lire_recus(chemin):
    with open(chemin) as f:
        return {int(r["s"]): (int(r["recus"]), float(r["delai_med_ms"])) for r in csv.DictReader(f)}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("emettre")
    e.add_argument("--dst", required=True)
    e.add_argument("--port", type=int, required=True)
    e.add_argument("--profil")
    e.add_argument("--const", type=float)
    e.add_argument("--duree", type=int, default=DUREE_JOURNEE)
    e.add_argument("--taille", type=int, default=1300)
    e.add_argument("--sortie", required=True)
    r = sub.add_parser("recevoir")
    r.add_argument("--ip", required=True)
    r.add_argument("--port", type=int, required=True)
    r.add_argument("--duree", type=int, required=True)
    r.add_argument("--sortie", required=True)
    a = ap.parse_args()
    if a.cmd == "emettre":
        if a.taille < TAILLE_MIN:
            ap.error("taille minimale %d octets" % TAILLE_MIN)
        profil = lire_profil(a.profil) if a.profil else profil_constant(a.const, a.duree)
        emettre(a.dst, a.port, profil, a.taille, a.sortie)
    else:
        recevoir(a.ip, a.port, a.duree, a.sortie)


if __name__ == "__main__":
    main()
