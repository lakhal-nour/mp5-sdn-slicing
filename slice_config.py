"""Lecture, validation et utilisation du fichier de slices (slices.json).

Utilise par slicing.py (Ryu, Python 3.9) et par les tests : pas de dependance
autre que la bibliotheque standard.

Une slice (non par defaut) est reconnue par un ou plusieurs criteres de "match" :
  - "ip"     : IP d'un hote (ex. l'UPF de la slice, ou cp pour la signalisation) ;
  - "subnet" : plage d'adresses des UE de la slice (servie par l'hote "ip") ;
  - "port"   : port TCP/UDP applicatif (partie 1).
"""
import copy
import ipaddress
import json


class ConfigError(Exception):
    pass


def load(path="slices.json"):
    with open(path) as f:
        cfg = json.load(f)
    validate(cfg)
    return cfg


def switch_number(name):
    """'s2' -> 2"""
    return int(name.lstrip("s"))


# ----------------------------------------------------------------------
# Validation (y compris le controle d'admission)
# ----------------------------------------------------------------------
def _validate_hosts(cfg, switches):
    hosts = cfg.get("hosts")
    if not isinstance(hosts, dict) or not hosts:
        raise ConfigError("section 'hosts' manquante ou vide")
    ips, places = [], []
    for name, h in hosts.items():
        try:
            ipaddress.ip_address(h.get("ip", ""))
        except ValueError:
            raise ConfigError(f"hote {name}: IP invalide")
        if not h.get("mac"):
            raise ConfigError(f"hote {name}: MAC manquante")
        if h.get("switch") not in switches:
            raise ConfigError(f"hote {name}: switch inconnu {h.get('switch')}")
        if not isinstance(h.get("port"), int):
            raise ConfigError(f"hote {name}: port manquant")
        ips.append(h["ip"])
        places.append((h["switch"], h["port"]))
    if len(set(ips)) != len(ips):
        raise ConfigError("deux hotes ont la meme IP")
    if len(set(places)) != len(places):
        raise ConfigError("deux hotes sur le meme port de switch")

    b = cfg.get("bottleneck", {})
    if (b.get("switch"), b.get("port")) not in places:
        raise ConfigError("goulot (bottleneck) : aucun hote sur ce switch/port")


def validate(cfg):
    cap = cfg.get("link_capacity_mbps")
    paths = cfg.get("paths", {})
    slices = cfg.get("slices", [])

    if not isinstance(cap, (int, float)) or cap <= 0:
        raise ConfigError("link_capacity_mbps doit être un nombre positif")
    if not slices:
        raise ConfigError("aucune slice définie")

    switches = {n for p in paths.values() for n in p}
    _validate_hosts(cfg, switches)
    host_ips = {h["ip"] for h in cfg["hosts"].values()}

    ids = [s.get("id") for s in slices]
    if len(set(ids)) != len(ids):
        raise ConfigError("identifiants de slice en double")

    queues = [s.get("queue") for s in slices]
    if len(set(queues)) != len(queues):
        raise ConfigError("numéros de file en double")

    defaults = [s for s in slices if s.get("default")]
    if len(defaults) != 1:
        raise ConfigError("il faut exactement une slice par défaut")

    ports, ips, subnets = [], [], []
    for s in slices:
        sid = s.get("id")
        if s.get("path") not in paths:
            raise ConfigError(f"{sid}: chemin inconnu")
        mn, mx = s.get("min_mbps"), s.get("max_mbps")
        if mn is None or mx is None or mn < 0 or mx < mn:
            raise ConfigError(f"{sid}: débits invalides (min <= max requis)")
        if mx > cap:
            raise ConfigError(f"{sid}: max dépasse la capacité du lien")
        if s.get("default"):
            continue
        m = s.get("match", {})
        if not any(k in m for k in ("port", "ip", "subnet")):
            raise ConfigError(f"{sid}: aucun critère (port, ip ou subnet)")
        if "port" in m:
            ports.append(m["port"])
        if "ip" in m:
            if m["ip"] not in host_ips:
                raise ConfigError(f"{sid}: l'IP {m['ip']} n'est pas celle d'un hôte")
            ips.append(m["ip"])
        if "subnet" in m:
            if "ip" not in m:
                raise ConfigError(f"{sid}: 'subnet' sans 'ip' (l'hôte qui sert les UE)")
            try:
                net = ipaddress.ip_network(m["subnet"])
            except ValueError:
                raise ConfigError(f"{sid}: plage invalide {m['subnet']}")
            for other_id, other in subnets:
                if net.overlaps(other):
                    raise ConfigError(f"{sid}: plage qui chevauche celle de {other_id}")
            subnets.append((sid, net))

    if len(set(ports)) != len(ports):
        raise ConfigError("un même port est utilisé par deux slices")
    if len(set(ips)) != len(ips):
        raise ConfigError("une même IP est utilisée par deux slices")

    # Controle d'admission
    total_min = sum(s["min_mbps"] for s in slices)
    if total_min > cap:
        raise ConfigError(
            f"somme des minimums ({total_min}) > capacité ({cap}): "
            "les garanties ne peuvent pas toutes être tenues")


# ----------------------------------------------------------------------
# Classification
# ----------------------------------------------------------------------
def default_slice(cfg):
    """La slice qui reçoit tout ce qui ne correspond à aucune autre."""
    return next(s for s in cfg["slices"] if s.get("default"))


def classify(cfg, port):
    """Renvoie la slice d'un flux d'après son port (TCP ou UDP)."""
    for s in cfg["slices"]:
        if s.get("match", {}).get("port") == port:
            return s
    return default_slice(cfg)


def classify_ports(cfg, ports):
    """ports = (port source, port destination), ou () si le paquet n'est ni TCP ni UDP.
    Un flux appartient à une slice si l'un de ses deux ports correspond
    (le trafic de retour a le port de la slice en port source)."""
    for s in cfg["slices"]:
        p = s.get("match", {}).get("port")
        if p is not None and p in ports:
            return s
    return default_slice(cfg)


def _ip_matches(sl, ip):
    m = sl.get("match", {})
    if m.get("ip") == ip:
        return True
    if "subnet" in m:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(m["subnet"])
    return False


def classify_packet(cfg, src_ip, dst_ip, ports=()):
    """Classe un paquet : d'abord par IP (source ou destination = IP de la slice,
    ou dans sa plage d'UE), puis par port, sinon slice par défaut.
    En cas de double correspondance, la première slice du fichier gagne."""
    for s in cfg["slices"]:
        if _ip_matches(s, src_ip) or _ip_matches(s, dst_ip):
            return s
    return classify_ports(cfg, ports)


# ----------------------------------------------------------------------
# Reseau : hotes, goulot, localisation des IP, chemins
# ----------------------------------------------------------------------
def hosts_by_ip(cfg):
    """IP -> {'name', 'mac', 'sw' (numero), 'port'}"""
    return {h["ip"]: {"name": name, "mac": h["mac"],
                      "sw": switch_number(h["switch"]), "port": h["port"]}
            for name, h in cfg["hosts"].items()}


def bottleneck(cfg):
    """(numero du switch, port) qui porte les files HTB."""
    b = cfg["bottleneck"]
    return switch_number(b["switch"]), b["port"]


def entry_ports(cfg):
    """{file: (numero du switch, port)} pour chaque slice reconnue par l'IP d'un hote
    (ex. embb -> port de upf1 sur s4). Ce qui ENTRE par ce port, c'est la demande de la
    slice AVANT le goulot : on la voit meme quand la file de s1 la retient ou la rejette."""
    hosts = hosts_by_ip(cfg)
    out = {}
    for s in cfg["slices"]:
        h = hosts.get(s.get("match", {}).get("ip"))
        if h is not None:
            out[s["queue"]] = (h["sw"], h["port"])
    return out


def ue_routes(cfg):
    """[(plage des UE, IP de l'hôte qui la sert)] d'après les slices.
    Slicing.py les garde au démarrage : une slice supprimée par l'API
    ne rend pas ses UE injoignables (leur trafic passe en best-effort)."""
    return [(ipaddress.ip_network(s["match"]["subnet"]), s["match"]["ip"])
            for s in cfg["slices"] if "subnet" in s.get("match", {})]


def locate(cfg, ip, routes=None):
    """Hôte vers lequel envoyer un paquet destiné à cette IP :
    l'hôte lui-même, ou l'UPF qui sert la plage de l'UE. None si inconnue.
    routes : résultat de ue_routes() (par défaut, calculé depuis cfg)."""
    hosts = hosts_by_ip(cfg)
    if ip in hosts:
        return hosts[ip]
    addr = ipaddress.ip_address(ip)
    for net, host_ip in (routes if routes is not None else ue_routes(cfg)):
        if addr in net:
            return hosts[host_ip]
    return None


def slice_path(cfg, sl, src_sw, dst_sw):
    """Liste des numéros de switches traversés par cette slice, de src_sw à dst_sw.
    Le chemin du fichier est écrit dans un sens ; il est retourné pour l'autre sens.
    Renvoie None si les extrémités ne correspondent pas."""
    if src_sw == dst_sw:
        return [src_sw]
    route = [switch_number(n) for n in cfg["paths"][sl["path"]]]
    if route[0] == src_sw and route[-1] == dst_sw:
        return route
    if route[0] == dst_sw and route[-1] == src_sw:
        return route[::-1]
    return None


# ----------------------------------------------------------------------
# Pannes de liens : chemin de secours
# ----------------------------------------------------------------------
def path_links(path):
    """[1, 2, 4] -> {frozenset({1, 2}), frozenset({2, 4})} : liens traversés."""
    return {frozenset(p) for p in zip(path, path[1:])}


def candidate_paths(cfg, sl, src_sw, dst_sw):
    """Chemin de la slice d'abord, puis les autres chemins du fichier qui relient
    les mêmes switches (dans le bon sens). Liste sans doublon."""
    out = []
    preferred = slice_path(cfg, sl, src_sw, dst_sw)
    if preferred is not None:
        out.append(preferred)
    for name in sorted(cfg["paths"]):
        p = slice_path(cfg, dict(sl, path=name), src_sw, dst_sw)
        if p is not None and p not in out:
            out.append(p)
    return out


def choose_path(candidates, down_links):
    """Premier chemin qui n'utilise aucun lien en panne.
    Retourne (chemin, repli) : repli = True si ce n'est pas le chemin préféré.
    (None, True) si tous les chemins sont coupés."""
    for i, p in enumerate(candidates):
        if not (path_links(p) & set(down_links)):
            return p, i > 0
    return None, True


def port_links(links):
    """{(switch, voisin): port} -> {(switch, port): frozenset({switch, voisin})} :
    quel lien est derrière chaque port d'un switch."""
    return {(sw, port): frozenset((sw, nbr)) for (sw, nbr), port in links.items()}


# ----------------------------------------------------------------------
# Modifications à chaud (API REST de slicing.py)
# Chaque fonction travaille sur une COPIE et la valide entièrement
# (contrôle d'admission compris) : en cas de refus, cfg reste inchangé.
# ----------------------------------------------------------------------
MODIFIABLE = ("min_mbps", "max_mbps", "path", "description")


def find_slice(cfg, sid):
    """La slice d'identifiant sid, ou None."""
    return next((s for s in cfg["slices"] if s.get("id") == sid), None)


def total_min(cfg):
    return sum(s["min_mbps"] for s in cfg["slices"])


def update_slice(cfg, sid, changes):
    """Nouvelle configuration où la slice sid a reçu les changements
    (min_mbps, max_mbps, path, description). Lève ConfigError si refusé."""
    if find_slice(cfg, sid) is None:
        raise KeyError(sid)
    if not isinstance(changes, dict) or not changes:
        raise ConfigError("rien à modifier (champs possibles : %s)" % ", ".join(MODIFIABLE))
    unknown = sorted(set(changes) - set(MODIFIABLE))
    if unknown:
        raise ConfigError("champ non modifiable : %s (possibles : %s)"
                          % (", ".join(unknown), ", ".join(MODIFIABLE)))
    for k in ("min_mbps", "max_mbps"):
        v = changes.get(k)
        if k in changes and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise ConfigError("%s doit être un nombre" % k)
    if "path" in changes and not isinstance(changes["path"], str):
        raise ConfigError("path doit être un nom de chemin")
    new = copy.deepcopy(cfg)
    find_slice(new, sid).update(changes)
    validate(new)
    return new


def delete_slice(cfg, sid):
    """Nouvelle configuration sans la slice sid. La slice par défaut
    (best-effort) ne peut pas être supprimée. Lève KeyError / ConfigError."""
    sl = find_slice(cfg, sid)
    if sl is None:
        raise KeyError(sid)
    if sl.get("default"):
        raise ConfigError("la slice par défaut (%s) ne peut pas être supprimée" % sid)
    new = copy.deepcopy(cfg)
    new["slices"] = [s for s in new["slices"] if s.get("id") != sid]
    validate(new)
    return new
