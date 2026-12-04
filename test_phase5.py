"""Tests de la phase 5 : slices.json v2 (5G), classification par IP, IP des UE.
Usage : python3 test_phase5.py"""
import copy
from slice_config import (load, validate, ConfigError, classify_packet, locate,
                          slice_path, bottleneck, hosts_by_ip)

cfg = load("slices.json")
ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


def rejects(name, mutate):
    c = copy.deepcopy(cfg)
    mutate(c)
    try:
        validate(c)
        check(name, False)
    except ConfigError:
        check(name, True)


def sl(src, dst, ports=()):
    return classify_packet(cfg, src, dst, ports)["id"]


by_id = {s["id"]: s for s in cfg["slices"]}
RAN, SRV, UPF1, UPF2, UPF3, CP, HBE = ("10.0.0.1", "10.0.0.4", "10.0.0.11",
                                       "10.0.0.12", "10.0.0.13", "10.0.0.20", "10.0.0.30")

# Fichier
check("fichier valide chargé (5 slices)", len(cfg["slices"]) == 5)
check("somme des minimums = 9,5", sum(s["min_mbps"] for s in cfg["slices"]) == 9.5)
check("goulot = s1 port 1 (vers ran)", bottleneck(cfg) == (1, 1))
check("7 hôtes", len(hosts_by_ip(cfg)) == 7)
check("files q0..q4", sorted(s["queue"] for s in cfg["slices"]) == [0, 1, 2, 3, 4])

# Tunnels GTP-U (en-tête extérieur, UDP 2152), dans les deux sens
check("GTP upf1 -> ran : embb",  sl(UPF1, RAN, (2152, 2152)) == "embb")
check("GTP ran -> upf1 : embb",  sl(RAN, UPF1, (2152, 2152)) == "embb")
check("GTP upf2 -> ran : urllc", sl(UPF2, RAN, (2152, 2152)) == "urllc")
check("GTP upf3 -> ran : mmtc",  sl(UPF3, RAN, (2152, 2152)) == "mmtc")

# Signalisation N2 (SCTP : pas de port vu par le contrôleur)
check("N2 ran -> cp : control", sl(RAN, CP) == "control")
check("N2 cp -> ran : control", sl(CP, RAN) == "control")

# Trafic des UE (après décapsulation, entre UPF et srv)
check("srv -> UE 10.45.0.2 : embb",   sl(SRV, "10.45.0.2", (5201, 40000)) == "embb")
check("UE 10.46.0.5 -> srv : urllc",  sl("10.46.0.5", SRV) == "urllc")
check("UE 10.47.0.20 -> srv : mmtc",  sl("10.47.0.20", SRV, (40000, 1883)) == "mmtc")

# Le reste
check("hbe -> ran iperf : best-effort", sl(HBE, RAN, (40000, 5201)) == "best-effort")
check("ICMP hbe -> srv : best-effort",  sl(HBE, SRV) == "best-effort")

# Localisation : où envoyer un paquet destiné à cette IP
check("ran est sur s1 port 1", (locate(cfg, RAN)["sw"], locate(cfg, RAN)["port"]) == (1, 1))
check("UE 10.45.0.2 -> upf1 (s4 port 4)", locate(cfg, "10.45.0.2")["name"] == "upf1"
      and locate(cfg, "10.45.0.2")["port"] == 4)
check("UE 10.46.1.1 -> upf2", locate(cfg, "10.46.1.1")["name"] == "upf2")
check("UE 10.47.0.120 -> upf3", locate(cfg, "10.47.0.120")["name"] == "upf3")
check("IP inconnue 10.0.0.99 -> None", locate(cfg, "10.0.0.99") is None)
check("IP inconnue 10.99.0.1 -> None", locate(cfg, "10.99.0.1") is None)

# Chemins (descendant : s4 -> s1)
check("embb s4->s1 = [4,3,1]",    slice_path(cfg, by_id["embb"], 4, 1) == [4, 3, 1])
check("urllc s4->s1 = [4,2,1]",   slice_path(cfg, by_id["urllc"], 4, 1) == [4, 2, 1])
check("mmtc s4->s1 = [4,3,1]",    slice_path(cfg, by_id["mmtc"], 4, 1) == [4, 3, 1])
check("control s1->s4 = [1,2,4]", slice_path(cfg, by_id["control"], 1, 4) == [1, 2, 4])
check("best-effort s4->s1 = [4,3,1]", slice_path(cfg, by_id["best-effort"], 4, 1) == [4, 3, 1])
check("srv -> upf1 (même switch) = [4]", slice_path(cfg, by_id["embb"], 4, 4) == [4])

# Refus de configurations invalides (dont contrôle d'admission)
rejects("refuse somme des minimums > capacité (embb min 7 -> 10,5)",
        lambda c: c["slices"][0].update(min_mbps=7))
rejects("refuse plages d'UE qui se chevauchent",
        lambda c: c["slices"][2]["match"].update(subnet="10.45.128.0/17"))
rejects("refuse plage invalide",
        lambda c: c["slices"][0]["match"].update(subnet="10.45.0.0/33"))
rejects("refuse IP de slice qui n'est pas un hôte",
        lambda c: c["slices"][0]["match"].update(ip="10.0.0.99"))
rejects("refuse même IP pour deux slices",
        lambda c: c["slices"][1]["match"].update(ip="10.0.0.11"))
rejects("refuse plage sans IP d'UPF",
        lambda c: c["slices"][0]["match"].pop("ip"))
rejects("refuse slice sans critère",
        lambda c: c["slices"][3].update(match={}))
rejects("refuse goulot sur un port sans hôte",
        lambda c: c.update(bottleneck={"switch": "s1", "port": 9}))
rejects("refuse hôte sur un switch inconnu",
        lambda c: c["hosts"]["hbe"].update(switch="s9"))
rejects("refuse deux hôtes avec la même IP",
        lambda c: c["hosts"]["hbe"].update(ip="10.0.0.4"))

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
