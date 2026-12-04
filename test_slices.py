import copy
from slice_config import load, validate, classify, ConfigError

cfg = load("slices_v1.json")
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

check("fichier valide chargé", True)
check("port 5004 -> video", classify(cfg, 5004)["id"] == "video")
check("port 1883 -> iot", classify(cfg, 1883)["id"] == "iot")
check("port 9999 -> best-effort", classify(cfg, 9999)["id"] == "best-effort")
check("somme des minimums = 8", sum(s["min_mbps"] for s in cfg["slices"]) == 8)

rejects("refuse somme des minimums > capacité",
        lambda c: c["slices"][0].update(min_mbps=9))
rejects("refuse id en double",
        lambda c: c["slices"][1].update(id="video"))
rejects("refuse file en double",
        lambda c: c["slices"][1].update(queue=0))
rejects("refuse chemin inconnu",
        lambda c: c["slices"][1].update(path="inconnu"))
rejects("refuse min > max",
        lambda c: c["slices"][1].update(min_mbps=3, max_mbps=2))
rejects("refuse deux slices par défaut",
        lambda c: c["slices"][0].update(default=True))
rejects("refuse port en double",
        lambda c: c["slices"][1]["match"].update(port=5004))

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
