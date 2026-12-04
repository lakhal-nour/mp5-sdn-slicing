from slice_config import load, classify_ports, slice_path

cfg = load("slices_v1.json")
ok = fail = 0

def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)

by_id = {s["id"]: s for s in cfg["slices"]}

check("40000 -> 5004 : video",        classify_ports(cfg, (40000, 5004))["id"] == "video")
check("5004 -> 40000 (retour) : video", classify_ports(cfg, (5004, 40000))["id"] == "video")
check("40000 -> 1883 : iot",          classify_ports(cfg, (40000, 1883))["id"] == "iot")
check("1883 -> 40000 (retour) : iot", classify_ports(cfg, (1883, 40000))["id"] == "iot")
check("40000 -> 5201 : best-effort",  classify_ports(cfg, (40000, 5201))["id"] == "best-effort")
check("sans port (ICMP) : best-effort", classify_ports(cfg, ())["id"] == "best-effort")

check("file video = 0", by_id["video"]["queue"] == 0)
check("file iot = 1", by_id["iot"]["queue"] == 1)
check("file best-effort = 2", by_id["best-effort"]["queue"] == 2)

check("video s1->s4 = [1,2,4]", slice_path(cfg, by_id["video"], 1, 4) == [1, 2, 4])
check("video retour s4->s1 = [4,2,1]", slice_path(cfg, by_id["video"], 4, 1) == [4, 2, 1])
check("iot s1->s4 = [1,3,4]", slice_path(cfg, by_id["iot"], 1, 4) == [1, 3, 4])
check("best-effort retour = [4,3,1]", slice_path(cfg, by_id["best-effort"], 4, 1) == [4, 3, 1])
check("meme switch (hvid->hiot) = [1]", slice_path(cfg, by_id["video"], 1, 1) == [1])
check("extremites inconnues (s2->s3) = None", slice_path(cfg, by_id["video"], 2, 3) is None)

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
