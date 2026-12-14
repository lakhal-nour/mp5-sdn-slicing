"""Tests de l'API REST de gestion des slices à chaud (logique + client OVSDB).
Usage : python3 -B test_api.py   (sans sudo, sans Ryu : un faux serveur OVSDB est lancé)"""
import json
import socket
import threading

from slice_config import (load, ConfigError, update_slice, delete_slice, find_slice,
                          total_min, locate, ue_routes, classify_packet)
from ovsdb_queues import Ovsdb, OvsdbError

cfg = load("slices.json")
ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


def raises(exc, f, *a):
    try:
        f(*a)
    except exc:
        return True
    return False


# ---------------------------------------------------------------- modifier
new = update_slice(cfg, "embb", {"min_mbps": 4})
check("embb 6 -> 4 Mbit/s accepté", find_slice(new, "embb")["min_mbps"] == 4)
check("somme des minimums 9,5 -> 7,5", total_min(new) == 7.5)
check("cfg d'origine inchangé (copie)", find_slice(cfg, "embb")["min_mbps"] == 6)
check("la file ne change pas (q0)", find_slice(new, "embb")["queue"] == 0)
check("embb min 4 max 4", find_slice(update_slice(cfg, "embb", {"min_mbps": 4, "max_mbps": 4}),
                                      "embb")["max_mbps"] == 4)
check("urllc chemin fast -> secondary",
      find_slice(update_slice(cfg, "urllc", {"path": "secondary"}), "urllc")["path"] == "secondary")

# Refus (contrôle d'admission et validation)
check("refus : embb min 7 (somme 10,5 > 10)", raises(ConfigError, update_slice, cfg, "embb", {"min_mbps": 7}))
check("refus : min > max", raises(ConfigError, update_slice, cfg, "urllc", {"min_mbps": 3}))
check("refus : max > capacité", raises(ConfigError, update_slice, cfg, "embb", {"max_mbps": 11}))
check("refus : chemin inconnu", raises(ConfigError, update_slice, cfg, "urllc", {"path": "s5"}))
check("refus : champ non modifiable (queue)", raises(ConfigError, update_slice, cfg, "embb", {"queue": 3}))
check("refus : champ non modifiable (match)", raises(ConfigError, update_slice, cfg, "embb", {"match": {}}))
check("refus : débit en texte", raises(ConfigError, update_slice, cfg, "embb", {"min_mbps": "4"}))
check("refus : débit booléen", raises(ConfigError, update_slice, cfg, "embb", {"min_mbps": True}))
check("refus : débit négatif", raises(ConfigError, update_slice, cfg, "embb", {"min_mbps": -1}))
check("refus : rien à modifier", raises(ConfigError, update_slice, cfg, "embb", {}))
check("slice inconnue -> KeyError", raises(KeyError, update_slice, cfg, "video4k", {"min_mbps": 1}))
check("après refus : 6 Mbit/s", find_slice(cfg, "embb")["min_mbps"] == 6)
# libérer de la place puis l'utiliser : 6->4 permet à urllc de monter à 2 (somme 8,5)
c2 = update_slice(update_slice(cfg, "embb", {"min_mbps": 4}), "urllc", {"min_mbps": 2, "max_mbps": 2})
check("embb 4 puis urllc min 2 : accepté (somme 8,5)", total_min(c2) == 8.5)

# ---------------------------------------------------------------- supprimer
sans_mmtc = delete_slice(cfg, "mmtc")
check("mmtc supprimée", find_slice(sans_mmtc, "mmtc") is None and len(sans_mmtc["slices"]) == 4)
check("cfg d'origine garde mmtc", find_slice(cfg, "mmtc") is not None)
check("refus : supprimer best-effort", raises(ConfigError, delete_slice, cfg, "best-effort"))
check("supprimer une slice inconnue -> KeyError", raises(KeyError, delete_slice, cfg, "video4k"))
check("trafic de upf3 -> best-effort après suppression",
      classify_packet(sans_mmtc, "10.0.0.13", "10.0.0.1")["id"] == "best-effort")
routes = ue_routes(cfg)
check("3 plages d'UE retenues au démarrage", len(routes) == 3)
check("capteur 10.47.0.5 toujours joignable (via upf3) avec les routes du démarrage",
      locate(sans_mmtc, "10.47.0.5", routes)["name"] == "upf3")
check("sans ces routes, il serait perdu", locate(sans_mmtc, "10.47.0.5") is None)
check("locate inchangé sans routes", locate(cfg, "10.45.0.2")["name"] == "upf1"
      and locate(cfg, "10.0.0.4")["name"] == "srv" and locate(cfg, "8.8.8.8") is None)


# ---------------------------------------------------------------- client OVSDB
class FakeOvsdb(threading.Thread):
    """Mini serveur OVSDB : un port s1-eth1, une QoS, deux files ; select et update."""
    def __init__(self):
        super().__init__(daemon=True)
        self.queue_rows = {"uq0": {"min-rate": "6000000", "max-rate": "10000000"},
                           "uq1": {"min-rate": "1000000", "max-rate": "2000000"}}
        self.requests = []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.addr = self.sock.getsockname()

    def op(self, o):
        w = o.get("where", [])
        if o["op"] == "select" and o["table"] == "Port":
            rows = [{"qos": ["uuid", "uqos"]}] if w[0][2] == "s1-eth1" else []
            return {"rows": rows}
        if o["op"] == "select" and o["table"] == "QoS":
            return {"rows": [{"queues": ["map", [[0, ["uuid", "uq0"]], [1, ["uuid", "uq1"]]]]}]}
        if o["op"] == "select" and o["table"] == "Queue":
            u = w[0][2][1]
            return {"rows": [{"_uuid": ["uuid", u],
                              "other_config": ["map", sorted(self.queue_rows[u].items())]}]}
        if o["op"] == "update" and o["table"] == "Queue":
            self.queue_rows[w[0][2][1]] = dict(o["row"]["other_config"][1])
            return {"count": 1}
        return {"error": "unsupported"}

    def run(self):
        while True:
            c, _ = self.sock.accept()
            req = json.loads(c.recv(65536).decode())
            self.requests.append(req)
            res = [self.op(o) for o in req["params"][1:]]
            data = json.dumps({"id": req["id"], "result": res, "error": None}).encode()
            c.sendall(data[:10])            # réponse en deux morceaux
            c.sendall(data[10:])
            c.close()


srv = FakeOvsdb()
srv.start()
db = Ovsdb(srv.addr)
qs = db.queues("s1-eth1")
check("OVSDB : 2 files lues sur s1-eth1", sorted(qs) == [0, 1] and qs[0][0] == "uq0")
check("OVSDB : q0 min 6 Mbit/s", qs[0][1]["min-rate"] == "6000000")
db.set_queue_rates("s1-eth1", 0, 4000000, 10000000)
check("OVSDB : q0 passe à 4 Mbit/s min (max 10)",
      srv.queue_rows["uq0"] == {"min-rate": "4000000", "max-rate": "10000000"})
check("OVSDB : q1 non touchée", srv.queue_rows["uq1"]["min-rate"] == "1000000")
last = srv.requests[-1]
check("OVSDB : la file est MODIFIÉE (update), pas recréée",
      last["method"] == "transact" and [o["op"] for o in last["params"][1:]] == ["update"])
check("OVSDB : file absente -> erreur", raises(OvsdbError, db.set_queue_rates, "s1-eth1", 7, 1, 2))
check("OVSDB : port inconnu -> erreur", raises(OvsdbError, db.queues, "s9-eth1"))
libre = socket.socket()
libre.bind(("127.0.0.1", 0))
port_libre = libre.getsockname()[1]
libre.close()
try:
    Ovsdb(("127.0.0.1", port_libre)).queues("s1-eth1")
    msg = ""
except OvsdbError as e:
    msg = str(e)
check("OVSDB injoignable -> erreur qui dit quoi lancer", "set-manager" in msg)

# ---------------------------------------------------------------- slicing.py / topo.py
src = open("slicing.py").read()
check("slicing.py : routes GET/PUT/DELETE /slices",
      all(x in src for x in ('methods=["GET"]', 'methods=["PUT"]', 'methods=["DELETE"]', '"/slices/{sid}"')))
check("slicing.py : localisation avec les routes du démarrage",
      "locate(self.cfg, ip.src, self.ue_routes)" in src)
check("topo.py : ouvre OVSDB en local pour l'API", "ptcp:6640:127.0.0.1" in open("topo.py").read())

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
