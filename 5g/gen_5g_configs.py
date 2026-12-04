#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MP5 - Phase 3 : genere les configurations 5G (Open5GS + UERANSIM) pour Mininet.

Principe : on part des fichiers par defaut installes sur la machine
(/etc/open5gs et ~/UERANSIM/config), on ne modifie que ce qui concerne
les slices et les adresses, et on ecrit le resultat dans ~/sdn/5g/.

Rien n'est lance ici : les fichiers seront utilises en phase 4, dans les
hotes Mininet (cp, upf1, upf2, upf3, ran).

Usage : python3 gen_5g_configs.py
"""
import copy
import os
import sys

import yaml

HOME = os.path.expanduser("~")
OPEN5GS_DIR = os.environ.get("OPEN5GS_DIR", "/etc/open5gs")
UERANSIM_DIR = os.environ.get("UERANSIM_DIR", os.path.join(HOME, "UERANSIM", "config"))
OUT = os.environ.get("OUT_DIR", os.path.join(HOME, "sdn", "5g"))

# ----------------------------------------------------------------------
# Plan d'adressage (le meme servira dans topo.py et slices.json)
# ----------------------------------------------------------------------
RAN_IP = "10.0.0.1"     # gNB + UE (UERANSIM), branche sur s1 par le goulot
SRV_IP = "10.0.0.4"     # serveur de mesure
CP_IP = "10.0.0.20"     # AMF, SMF, NRF, ... + MongoDB
HBE_IP = "10.0.0.30"    # trafic de fond (hors 5G)

PLMN = {"mcc": 999, "mnc": 70}
TAC = 1
SD = "000001"           # meme SD pour les 3 slices : seul le SST les distingue

# Une entree par slice 5G. L'UPF est choisi par le SMF grace au DNN.
SLICES = [
    {"name": "embb",  "sst": 1, "dnn": "embb",  "upf": "upf1", "upf_ip": "10.0.0.11",
     "subnet": "10.45.0.0/16", "gateway": "10.45.0.1"},
    {"name": "urllc", "sst": 2, "dnn": "urllc", "upf": "upf2", "upf_ip": "10.0.0.12",
     "subnet": "10.46.0.0/16", "gateway": "10.46.0.1"},
    {"name": "mmtc",  "sst": 3, "dnn": "mmtc",  "upf": "upf3", "upf_ip": "10.0.0.13",
     "subnet": "10.47.0.0/16", "gateway": "10.47.0.1"},
]

# Abonnes : (nom du fichier UE, slice, premier IMSI, nombre d'UE)
UES = [
    ("ue-embb",  "embb",  "999700000000001", 1),    # telephone (video)
    ("ue-urllc", "urllc", "999700000000002", 1),    # robot (faible latence)
    ("ue-mmtc",  "mmtc",  "999700000000101", 20),   # 20 capteurs IoT
]


# ----------------------------------------------------------------------
# Outils
# ----------------------------------------------------------------------
def load(path):
    if not os.path.exists(path):
        sys.exit("Fichier introuvable : %s" % path)
    with open(path) as f:
        return yaml.safe_load(f)


def save(data, *parts):
    path = os.path.join(OUT, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("# Genere par gen_5g_configs.py - ne pas modifier a la main\n")
        yaml.safe_dump(data, f, default_flow_style=False, sort_keys=False)
    print("  ecrit : %s" % os.path.relpath(path, OUT))
    return path


def s_nssai_open5gs(sl):
    return {"sst": sl["sst"], "sd": SD}            # SD en texte : '000001'


def s_nssai_ueransim(sl):
    return {"sst": sl["sst"], "sd": int(SD, 16)}   # SD en nombre pour UERANSIM


# ----------------------------------------------------------------------
# Plan de controle (hote cp)
# ----------------------------------------------------------------------
def gen_amf():
    cfg = load(os.path.join(OPEN5GS_DIR, "amf.yaml"))
    amf = cfg["amf"]
    amf["ngap"]["server"] = [{"address": CP_IP}]          # la gNB vient ici (N2)
    amf["guami"][0]["plmn_id"] = dict(PLMN)
    amf["tai"] = [{"plmn_id": dict(PLMN), "tac": TAC}]
    amf["plmn_support"] = [{"plmn_id": dict(PLMN),
                            "s_nssai": [s_nssai_open5gs(s) for s in SLICES]}]
    save(cfg, "cp", "amf.yaml")


def gen_nssf():
    cfg = load(os.path.join(OPEN5GS_DIR, "nssf.yaml"))
    client = cfg["nssf"]["sbi"]["client"]
    nrf_uri = client["nsi"][0]["uri"]                       # garde l'URI par defaut
    client["nsi"] = [{"uri": nrf_uri, "s_nssai": s_nssai_open5gs(s)} for s in SLICES]
    save(cfg, "cp", "nssf.yaml")


def gen_smf():
    cfg = load(os.path.join(OPEN5GS_DIR, "smf.yaml"))
    smf = cfg["smf"]
    smf["pfcp"]["server"] = [{"address": CP_IP}]           # les UPF se connectent ici
    smf["pfcp"]["client"] = {"upf": [{"address": s["upf_ip"], "dnn": [s["dnn"]]}
                                     for s in SLICES]}
    smf["session"] = [{"subnet": s["subnet"], "gateway": s["gateway"], "dnn": s["dnn"]}
                      for s in SLICES]
    smf["info"] = [{"s_nssai": [dict(s_nssai_open5gs(s), dnn=[s["dnn"]]) for s in SLICES]}]
    save(cfg, "cp", "smf.yaml")


# ----------------------------------------------------------------------
# Plan de donnees : un UPF par slice (hotes upf1, upf2, upf3)
# ----------------------------------------------------------------------
def gen_upfs():
    base = load(os.path.join(OPEN5GS_DIR, "upf.yaml"))
    for s in SLICES:
        cfg = copy.deepcopy(base)
        cfg.setdefault("logger", {}).setdefault("file", {})["path"] = \
            "/var/log/open5gs/%s.log" % s["upf"]
        upf = cfg["upf"]
        upf["pfcp"]["server"] = [{"address": s["upf_ip"]}]
        upf["pfcp"].pop("client", None)
        upf["gtpu"]["server"] = [{"address": s["upf_ip"]}]  # bout du tunnel GTP (N3)
        upf["session"] = [{"subnet": s["subnet"], "gateway": s["gateway"]}]
        if "metrics" in upf:
            upf["metrics"]["server"] = [{"address": s["upf_ip"], "port": 9090}]
        save(cfg, "upf", "%s.yaml" % s["upf"])


# ----------------------------------------------------------------------
# Antenne et terminaux (hote ran)
# ----------------------------------------------------------------------
def gen_gnb():
    cfg = load(os.path.join(UERANSIM_DIR, "open5gs-gnb.yaml"))
    cfg["mcc"], cfg["mnc"], cfg["tac"] = "%03d" % PLMN["mcc"], "%02d" % PLMN["mnc"], TAC
    cfg["linkIp"] = cfg["ngapIp"] = cfg["gtpIp"] = RAN_IP
    cfg["amfConfigs"] = [{"address": CP_IP, "port": 38412}]
    cfg["slices"] = [s_nssai_ueransim(s) for s in SLICES]
    save(cfg, "ran", "gnb.yaml")


def gen_ues():
    base = load(os.path.join(UERANSIM_DIR, "open5gs-ue.yaml"))
    by_name = {s["name"]: s for s in SLICES}
    for fname, slice_name, imsi, _count in UES:
        s = by_name[slice_name]
        cfg = copy.deepcopy(base)
        cfg["supi"] = "imsi-%s" % imsi
        cfg["mcc"], cfg["mnc"] = "%03d" % PLMN["mcc"], "%02d" % PLMN["mnc"]
        cfg["gnbSearchList"] = [RAN_IP]
        cfg["sessions"] = [{"type": "IPv4", "apn": s["dnn"], "slice": s_nssai_ueransim(s)}]
        cfg["configured-nssai"] = [s_nssai_ueransim(s)]
        cfg["default-nssai"] = [s_nssai_ueransim(s)]
        save(cfg, "ran", "%s.yaml" % fname)
    return base


# ----------------------------------------------------------------------
# Abonnes (script a lancer plus tard, dans l'hote cp, MongoDB demarre)
# ----------------------------------------------------------------------
def gen_subscribers(ue_base):
    key, opc = ue_base["key"], ue_base["op"]
    by_name = {s["name"]: s for s in SLICES}
    lines = [
        "#!/bin/bash",
        "# Genere par gen_5g_configs.py : inscrit tous les abonnes dans MongoDB.",
        "# A lancer dans l'hote cp, une fois MongoDB demarre.",
        "set -e",
        "DBCTL=${DBCTL:-open5gs-dbctl}",
        "$DBCTL reset",
    ]
    for fname, slice_name, imsi, count in UES:
        s = by_name[slice_name]
        lines.append("# %s : slice %s (SST %d), %d abonne(s)" % (fname, slice_name, s["sst"], count))
        first = int(imsi)
        for i in range(count):
            lines.append("$DBCTL add_ue_with_slice %015d %s %s %s %d %s"
                         % (first + i, key, opc, s["dnn"], s["sst"], SD))
    # countDocuments et non showfiltered : mongosh n'affiche que 20 documents
    lines.append('DB_URI=${DB_URI:-mongodb://localhost/open5gs}')
    lines.append('echo "*** $(mongosh --quiet --eval \'db.subscribers.countDocuments()\' '
                 '$DB_URI) abonnes inscrits (attendu : %d)"' % sum(u[3] for u in UES))
    path = os.path.join(OUT, "add_subscribers.sh")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(path, 0o755)
    print("  ecrit : add_subscribers.sh")


def main():
    print("Generation des configurations 5G dans %s" % OUT)
    gen_amf()
    gen_nssf()
    gen_smf()
    gen_upfs()
    gen_gnb()
    ue_base = gen_ues()
    gen_subscribers(ue_base)
    print("Termine : %d slices, %d abonnes."
          % (len(SLICES), sum(u[3] for u in UES)))


if __name__ == "__main__":
    main()
