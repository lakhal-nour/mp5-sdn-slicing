# -*- coding: utf-8 -*-
"""
MP5 - Modifier a chaud les files HTB d'Open vSwitch (sans ovs-vsctl).

Ryu tourne dans Docker (pas d'ovs-vsctl dedans) : on parle directement a la base
de configuration d'OVS (OVSDB, protocole JSON-RPC de la RFC 7047), ouverte en TCP
sur la machine par topo.py :  ovs-vsctl set-manager ptcp:6640:127.0.0.1

On MODIFIE la file existante (other_config:min-rate / max-rate) : OVS change la
classe HTB avec "tc class change", la file n'est pas detruite, le flux n'est pas coupe.

Bibliotheque standard uniquement (utilisable dans Ryu et dans les tests).
"""
import json
import socket

DEFAULT_ADDR = ("127.0.0.1", 6640)


class OvsdbError(Exception):
    pass


def _uuid(u):
    return ["uuid", u]


def _map_to_dict(m):
    """["map", [[k, v], ...]] -> {k: v}"""
    return {k: v for k, v in m[1]} if m and m[0] == "map" else {}


class Ovsdb(object):
    def __init__(self, addr=DEFAULT_ADDR, timeout=3.0):
        self.addr = addr
        self.timeout = timeout
        self._id = 0

    def transact(self, ops):
        """Envoie une transaction, renvoie la liste des resultats (un par operation)."""
        self._id += 1
        req = {"method": "transact", "params": ["Open_vSwitch"] + ops, "id": self._id}
        try:
            s = socket.create_connection(self.addr, timeout=self.timeout)
        except OSError as e:
            raise OvsdbError("OVSDB injoignable sur %s:%d (%s). "
                             "Lancer : sudo ovs-vsctl set-manager ptcp:%d:%s"
                             % (self.addr[0], self.addr[1], e, self.addr[1], self.addr[0]))
        try:
            s.sendall(json.dumps(req).encode())
            buf, dec = b"", json.JSONDecoder()
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    raise OvsdbError("connexion OVSDB fermee")
                buf += chunk
                try:
                    rep, _ = dec.raw_decode(buf.decode())
                except ValueError:
                    continue                    # reponse incomplete
                if rep.get("id") == self._id:
                    break
                buf = b""                       # autre message (echo...) : ignore
        except socket.timeout:
            raise OvsdbError("OVSDB ne repond pas")
        finally:
            s.close()
        if rep.get("error"):
            raise OvsdbError(str(rep["error"]))
        results = rep.get("result", [])
        for r in results:
            if isinstance(r, dict) and r.get("error"):
                raise OvsdbError("%s : %s" % (r["error"], r.get("details", "")))
        return results

    def queues(self, port_name):
        """{numero de file: (uuid, other_config dict)} pour le port (ex. s1-eth1)."""
        r = self.transact([{"op": "select", "table": "Port",
                            "where": [["name", "==", port_name]], "columns": ["qos"]}])
        rows = r[0]["rows"]
        if not rows:
            raise OvsdbError("port %s inconnu d'OVS" % port_name)
        qos = rows[0]["qos"]
        if qos[0] != "uuid":                    # ["set", []] : pas de QoS
            raise OvsdbError("aucune QoS sur %s (qos_from_slices.py pas lance ?)" % port_name)
        r = self.transact([{"op": "select", "table": "QoS",
                            "where": [["_uuid", "==", qos]], "columns": ["queues"]}])
        qmap = {int(k): v[1] for k, v in r[0]["rows"][0]["queues"][1]}
        if not qmap:
            return {}
        r = self.transact([{"op": "select", "table": "Queue",
                            "where": [["_uuid", "==", _uuid(u)]],
                            "columns": ["_uuid", "other_config"]} for u in qmap.values()])
        conf = {res["rows"][0]["_uuid"][1]: _map_to_dict(res["rows"][0]["other_config"])
                for res in r if res["rows"]}
        return {q: (u, conf.get(u, {})) for q, u in qmap.items()}

    def set_queue_rates(self, port_name, queue_no, min_bits, max_bits):
        """Change min-rate / max-rate de la file numero queue_no du port (a chaud)."""
        qs = self.queues(port_name)
        if queue_no not in qs:
            raise OvsdbError("file q%d absente de %s" % (queue_no, port_name))
        u, conf = qs[queue_no]
        conf = dict(conf)
        conf["min-rate"], conf["max-rate"] = str(int(min_bits)), str(int(max_bits))
        self.transact([{"op": "update", "table": "Queue",
                        "where": [["_uuid", "==", _uuid(u)]],
                        "row": {"other_config": ["map", sorted(conf.items())]}}])
