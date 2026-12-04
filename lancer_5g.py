# -*- coding: utf-8 -*-
"""
MP5 - Phase 7 : lancer la 5G (Open5GS + UERANSIM) dans les hotes Mininet,
puis mesurer les slices sous congestion. Appele par topo.py (modes 5g et mesure5g).

  cp    : MongoDB (base separee dans 5g/run/db) + abonnes + NRF, SCP, AUSF, UDM,
          UDR, PCF, BSF, NSSF, AMF, SMF
  upf1-3: interface ogstun + open5gs-upfd (une slice chacun)
  ran   : nr-gnb + nr-ue (telephone, robot, 20 capteurs)

Prerequis : services systemd arretes (sudo systemctl stop 'open5gs-*' mongod).
Les logs vont dans 5g/run/logs/. Seuls les processus lances ici sont arretes.
"""
import ipaddress
import json
import os
import re
import subprocess
import time

from mininet.log import info

HERE = os.path.dirname(os.path.abspath(__file__))
G5 = os.path.join(HERE, "5g")
RUN = os.path.join(G5, "run")
LOGS = os.path.join(RUN, "logs")
DB = os.path.join(RUN, "db")
# ~ vaut /root sous sudo : on part du dossier du projet (/home/<user>/sdn)
UERANSIM = os.environ.get("UERANSIM_BUILD",
                          os.path.join(os.path.dirname(HERE), "UERANSIM", "build"))

# Fonctions reseau du coeur, dans l'ordre de demarrage. Config : 5g/cp/ si generee
# (amf, smf, nssf), sinon celle de /etc/open5gs (adresses 127.0.0.x internes a cp).
NF_ORDRE = ["nrf", "scp", "ausf", "udm", "udr", "pcf", "bsf", "nssf", "amf", "smf"]
UPFS = ["upf1", "upf2", "upf3"]
# fichier UE, nombre d'UE lances par ce fichier
UES = [("ue-embb", 1), ("ue-urllc", 1), ("ue-mmtc", 20)]

DUREE = 20                 # duree des mesures (s)
PORT_BE = 5201             # iperf3 best-effort (hbe -> ran)


# ----------------------------------------------------------------------
# Fonctions pures (testees par test_phase7.py, sans sudo)
# ----------------------------------------------------------------------
def ue_slices(cfg):
    """[(id de slice, plage ipaddress, hote UPF)] pour les slices qui ont des UE."""
    hosts = {h["ip"]: name for name, h in cfg["hosts"].items()}
    out = []
    for s in cfg["slices"]:
        m = s.get("match", {})
        if "subnet" in m:
            out.append((s["id"], ipaddress.ip_network(m["subnet"]), hosts[m["ip"]]))
    return out


def passerelle(subnet):
    """10.45.0.0/16 -> ('10.45.0.1', 16) : adresse de ogstun dans l'UPF."""
    net = ipaddress.ip_network(subnet)
    return str(net.network_address + 1), net.prefixlen


def parse_ue_ips(cfg, sortie_ip_addr):
    """Sortie de 'ip -4 -o addr show' dans ran -> {slice: [IP des UE, triees]}."""
    res = {sid: [] for sid, _, _ in ue_slices(cfg)}
    for ligne in sortie_ip_addr.splitlines():
        m = re.search(r"\d+:\s+(uesimtun\d+)\s+inet\s+([\d.]+)", ligne)
        if not m:
            continue
        ip = ipaddress.ip_address(m.group(2))
        for sid, net, _ in ue_slices(cfg):
            if ip in net:
                res[sid].append(str(ip))
    for sid in res:
        res[sid].sort(key=ipaddress.ip_address)
    return res


# On lit le code de retour de mongosh, pas son affichage : dans un hote Mininet
# (pseudo-terminal), mongosh colore ses reponses ("1" devient "\x1b[33m1\x1b[39m").
CMD_PING_MONGO = ("mongosh --quiet --eval 'quit(db.runCommand({ping:1}).ok ? 0 : 1)' "
                  "mongodb://localhost/open5gs > /dev/null 2>&1; echo RC=$?")


def mongo_pret(sortie):
    """Sortie de CMD_PING_MONGO -> True si MongoDB a repondu."""
    return re.search(r"\bRC=0\b", sortie) is not None


def sans_couleurs(texte):
    """Retire les codes de couleur ANSI."""
    return re.sub(r"\x1b\[[0-9;]*m", "", texte)


def ping_detail(sortie):
    """Sortie de ping -> dict : liste des latences (ms), moyenne, mediane, min, max,
    1er ping, pertes %. Les valeurs sont None si aucune reponse."""
    rtts = [float(x) for x in re.findall(r"time=([\d.]+) ms", sortie)]
    pertes = parse_ping(sortie)[1]
    if not rtts:
        return {"rtts": [], "moyenne": None, "mediane": None, "min": None, "max": None,
                "premier": None, "pertes": pertes}
    tri = sorted(rtts)
    n = len(tri)
    mediane = tri[n // 2] if n % 2 else (tri[n // 2 - 1] + tri[n // 2]) / 2
    return {"rtts": rtts, "moyenne": sum(rtts) / n, "mediane": mediane, "min": tri[0],
            "max": tri[-1], "premier": rtts[0], "pertes": pertes}


def parse_ping(sortie):
    """Sortie de ping -> (latence moyenne ms ou None, pertes %)."""
    m = re.search(r"([\d.]+)% packet loss", sortie)
    pertes = float(m.group(1)) if m else 100.0
    m = re.search(r"= [\d.]+/([\d.]+)/", sortie)
    return (float(m.group(1)) if m else None), pertes


def lire_iperf(fichier):
    """Rapport JSON du serveur iperf3 (UDP) -> (debit Mbit/s, gigue ms, pertes %) ou None."""
    try:
        with open(fichier) as f:
            rapport = json.load(f)
        fin = rapport["end"]
        s = fin.get("sum_received") or fin["sum"]
        octets = sum(i["sum"]["bytes"] for i in rapport.get("intervals", []))
        duree = sum(i["sum"]["seconds"] for i in rapport.get("intervals", []))
        debit = octets * 8 / duree / 1e6 if octets > 0 and duree > 0 \
            else s.get("bits_per_second", 0) / 1e6
        return debit, s.get("jitter_ms", 0), s.get("lost_percent", 0)
    except Exception:
        return None


def agreger(resultats):
    """Plusieurs flux (capteurs) -> (debit total, gigue moyenne, pertes moyennes, nb rapports)."""
    ok = [r for r in resultats if r is not None]
    if not ok:
        return None
    n = len(ok)
    return (sum(r[0] for r in ok), sum(r[1] for r in ok) / n, sum(r[2] for r in ok) / n, n)


# Surcout d'un paquet 5G sur le goulot (octets) : IP+UDP interieurs 28, GTP-U 8 + extension 8,
# IP+UDP exterieurs 28, Ethernet 14. Les files HTB garantissent un debit SUR LE FIL.
SURCOUT_GTP = 86
SURCOUT_ETH = 42          # trafic hors tunnel (best-effort) : IP+UDP 28 + Ethernet 14

# Debits demandes (Mbit/s utiles) et taille des paquets (octets utiles), choisis pour que
# chaque slice 5G reste SOUS son minimum garanti une fois le surcout GTP-U compte
# (mesure n°1 : 6M / 1M / 20x40k depassaient les garanties sur le fil).
DEMANDES = {
    "embb":  (5.5, 1300),     # ~5,9 Mbit/s sur le fil  (min 6)
    "urllc": (0.6, 200),      # ~0,9 Mbit/s sur le fil  (min 1)
    "mmtc":  (0.02, 100),     # par capteur ; x20 = ~0,7 Mbit/s sur le fil (min 1)
    "best-effort": (20, 1400),
}


def sur_le_fil(mbps, taille, surcout=SURCOUT_GTP):
    """Debit utile -> debit occupe sur le goulot, en-tetes compris."""
    return mbps * (taille + surcout) / taille


def _opts(groupe):
    mbps, taille = DEMANDES[groupe]
    return "-u -b %gK -l %d" % (mbps * 1000, taille)


def scenario(ue_ips):
    """Flux de la mesure (sens descendant). Retourne une liste de dicts :
    groupe, hote client, IP destination, port, options iperf3."""
    flux = []
    if ue_ips.get("embb"):
        flux.append(dict(groupe="embb", client="srv", dst=ue_ips["embb"][0],
                         port=5004, opts=_opts("embb")))
    if ue_ips.get("urllc"):
        flux.append(dict(groupe="urllc", client="srv", dst=ue_ips["urllc"][0],
                         port=5005, opts=_opts("urllc")))
    for i, ip in enumerate(ue_ips.get("mmtc", [])):
        flux.append(dict(groupe="mmtc", client="srv", dst=ip,
                         port=5301 + i, opts=_opts("mmtc")))
    flux.append(dict(groupe="best-effort", client="hbe", dst="10.0.0.1",
                     port=PORT_BE, opts=_opts("best-effort")))
    return flux


DEMANDE = {"embb": "5,5 Mbit/s", "urllc": "0,6 Mbit/s", "mmtc": "20 x 20 kbit/s",
           "best-effort": "20 Mbit/s"}


def parse_tc(sortie):
    """Sortie de 'tc -s class show dev s1-eth1' -> {file: (octets envoyes, paquets, rejetes)}.
    OVS : la file N est la classe HTB 1:(N+1) (numero en hexadecimal) ; 1:fffe est la racine."""
    res = {}
    for m in re.finditer(r"class htb 1:([0-9a-f]+) .*?\n\s*Sent (\d+) bytes (\d+) pkt \(dropped (\d+)",
                         sortie):
        minor = int(m.group(1), 16)
        if minor == 0xfffe:
            continue
        res[minor - 1] = (int(m.group(2)), int(m.group(3)), int(m.group(4)))
    return res


def diff_tc(avant, apres, duree):
    """Compteurs avant/apres -> {file: (Mbit/s sur le fil, paquets rejetes)}."""
    return {q: ((apres[q][0] - avant.get(q, (0, 0, 0))[0]) * 8 / duree / 1e6,
                apres[q][2] - avant.get(q, (0, 0, 0))[2]) for q in apres}


# ----------------------------------------------------------------------
# Lancement (dans Mininet, en root)
# ----------------------------------------------------------------------
class Cinq_G(object):
    def __init__(self, net, cfg):
        self.net, self.cfg = net, cfg
        self.pids = []                 # (hote, pid, nom)

    def bg(self, hote, cmd, nom):
        """Lance cmd en arriere-plan dans l'hote, log dans 5g/run/logs/<nom>.log."""
        log = os.path.join(LOGS, nom + ".log")
        h = self.net.get(hote)
        pid = h.cmd("%s > %s 2>&1 & echo $!" % (cmd, log)).strip().split()[-1]
        self.pids.append((h, pid, nom))
        return log

    @staticmethod
    def attendre(fichier, motif, timeout, compte=1):
        """Attend que motif apparaisse 'compte' fois dans le fichier."""
        fin = time.time() + timeout
        while time.time() < fin:
            try:
                with open(fichier, errors="replace") as f:
                    if len(re.findall(motif, f.read())) >= compte:
                        return True
            except IOError:
                pass
            time.sleep(1)
        return False

    def demarrer(self):
        os.makedirs(LOGS, exist_ok=True)
        os.makedirs(DB, exist_ok=True)
        for f in os.listdir(LOGS):
            os.remove(os.path.join(LOGS, f))
        cp = self.net.get("cp")

        # 1. MongoDB + abonnes (base separee : celle du systeme n'est pas touchee)
        info("*** 5G : MongoDB dans cp\n")
        self.bg("cp", "mongod --dbpath %s --bind_ip 127.0.0.1 --port 27017 --nounixsocket" % DB,
                "mongod")
        fin = time.time() + 30
        while time.time() < fin:
            if mongo_pret(cp.cmd(CMD_PING_MONGO)):
                break
            time.sleep(1)
        else:
            raise RuntimeError("MongoDB ne demarre pas (voir 5g/run/logs/mongod.log)")
        info("*** 5G : inscription des abonnes (environ 30 s)\n")
        sortie = cp.cmd("bash %s 2>&1 | tail -1" % os.path.join(G5, "add_subscribers.sh"))
        info("    %s\n" % sans_couleurs(sortie).strip())

        # 2. UPF (avant le SMF, qui va s'y associer en PFCP)
        for upf in UPFS:
            s = next(x for x in ue_slices(self.cfg) if x[2] == upf)
            gw, plen = passerelle(str(s[1]))
            h = self.net.get(upf)
            h.cmd("ip tuntap add name ogstun mode tun 2>/dev/null; "
                  "ip addr replace %s/%d dev ogstun; ip link set ogstun up" % (gw, plen))
            self.bg(upf, "open5gs-upfd -c %s -l %s" % (
                os.path.join(G5, "upf", upf + ".yaml"), os.path.join(LOGS, upf + ".log")),
                upf + "-console")
        info("*** 5G : upf1-3 lances (ogstun cree)\n")

        # 3. Coeur 5G dans cp
        for nf in NF_ORDRE:
            conf = os.path.join(G5, "cp", nf + ".yaml")
            if not os.path.exists(conf):
                conf = "/etc/open5gs/%s.yaml" % nf
            self.bg("cp", "open5gs-%sd -c %s -l %s" % (nf, conf, os.path.join(LOGS, nf + ".log")),
                    nf + "-console")
            time.sleep(1 if nf in ("nrf", "scp") else 0.3)
        info("*** 5G : coeur lance dans cp (%s)\n" % ", ".join(NF_ORDRE))
        smf_log = os.path.join(LOGS, "smf.log")
        if self.attendre(smf_log, r"PFCP associated", 30, compte=len(UPFS)):
            info("*** 5G : SMF associe aux 3 UPF (PFCP) OK\n")
        else:
            info("!!! SMF : association PFCP incomplete (voir 5g/run/logs/smf.log)\n")

        # 4. gNB puis UE dans ran
        gnb_log = self.bg("ran", "%s/nr-gnb -c %s" % (UERANSIM, os.path.join(G5, "ran", "gnb.yaml")),
                          "gnb")
        if self.attendre(gnb_log, r"NG Setup procedure is successful", 20):
            info("*** 5G : gNB connectee a l'AMF (N2) OK\n")
        else:
            info("!!! gNB : NG Setup echoue (voir 5g/run/logs/gnb.log et amf.log)\n")
        for fichier, n in UES:
            opts = " -n %d -t 300" % n if n > 1 else ""
            self.bg("ran", "%s/nr-ue -c %s%s" % (UERANSIM, os.path.join(G5, "ran", fichier + ".yaml"),
                                                   opts), fichier)
        return self.attendre_ues()

    def attendre_ues(self, timeout=90):
        attendu = {"embb": 1, "urllc": 1, "mmtc": 20}
        fin = time.time() + timeout
        while True:
            ips = parse_ue_ips(self.cfg, self.net.get("ran").cmd("ip -4 -o addr show"))
            if all(len(ips.get(k, [])) >= v for k, v in attendu.items()) or time.time() > fin:
                break
            time.sleep(2)
        info("*** 5G : terminaux connectes\n")
        info("    %-6s %-8s %s\n" % ("Slice", "UE", "Adresses"))
        for sid, n in attendu.items():
            l = ips.get(sid, [])
            etat = "OK" if len(l) >= n else "!!! INCOMPLET"
            apercu = ", ".join(l[:3]) + (" ..." if len(l) > 3 else "")
            info("    %-6s %2d/%-5d %s  %s\n" % (sid, len(l), n, apercu, etat))
        return ips

    def arreter(self):
        for h, pid, nom in reversed(self.pids):
            h.cmd("kill %s 2>/dev/null" % pid)
        time.sleep(2)
        for h, pid, nom in self.pids:
            h.cmd("kill -9 %s 2>/dev/null" % pid)
        self.pids = []
        info("*** 5G arretee (logs dans 5g/run/logs/)\n")


# ----------------------------------------------------------------------
# Mesure sous congestion
# ----------------------------------------------------------------------
def mesurer(net, ue_ips, etiquette, port_goulot="s1-eth1"):
    flux = scenario(ue_ips)
    ran, srv = net.get("ran"), net.get("srv")
    info("\n*** Mesure [%s] : embb %s + urllc %s + mmtc %s + best-effort %s, %d s, goulot 10 Mbit/s\n"
         % (etiquette, DEMANDE["embb"], DEMANDE["urllc"], DEMANDE["mmtc"], DEMANDE["best-effort"], DUREE))
    tc_cmd = ["tc", "-s", "class", "show", "dev", port_goulot]
    tc_avant = parse_tc(subprocess.run(tc_cmd, stdout=subprocess.PIPE, universal_newlines=True).stdout)

    # Serveurs iperf3 dans ran, lies a l'IP de chaque UE (le trafic passe par le tunnel)
    for f in flux:
        f["json"] = "/tmp/mp5_5g_%d.json" % f["port"]
        ran.cmd("rm -f %s; iperf3 -s -B %s -p %d -1 -J --logfile %s &"
                % (f["json"], f["dst"], f["port"], f["json"]))
    time.sleep(2)
    for f in flux:
        net.get(f["client"]).cmd("iperf3 -c %s -p %d %s -t %d > /dev/null 2>&1 &"
                                 % (f["dst"], f["port"], f["opts"], DUREE))
    time.sleep(3)
    ping = None
    if ue_ips.get("urllc"):
        info("*** Latence du robot (ping srv -> %s pendant la congestion)\n" % ue_ips["urllc"][0])
        ping = ping_detail(srv.cmd("ping -c %d -i 1 %s" % (DUREE - 6, ue_ips["urllc"][0])))
    time.sleep(6)
    tc_apres = parse_tc(subprocess.run(tc_cmd, stdout=subprocess.PIPE, universal_newlines=True).stdout)
    # Les flux durent DUREE s : on divise par DUREE, pas par toute la duree de la mesure
    files = diff_tc(tc_avant, tc_apres, DUREE)

    # Rapports (celui du best-effort peut arriver en retard)
    res, limite = {}, time.time() + 40
    while time.time() < limite and len(res) < len(flux):
        for f in flux:
            if f["port"] not in res:
                r = lire_iperf(f["json"])
                if r is not None:
                    res[f["port"]] = r
        time.sleep(1)
    for h in ("ran", "srv", "hbe"):
        net.get(h).cmd("pkill iperf3")

    groupes = {}
    for f in flux:
        groupes.setdefault(f["groupe"], []).append(res.get(f["port"]))
    lignes = ["", "Resultats 5G [%s] (mesures cote terminaux, sens descendant)" % etiquette,
              "%-12s %-16s %-14s %-10s %-8s" % ("Slice", "Demande", "Recu (Mbit/s)", "Gigue (ms)",
                                               "Pertes"), "-" * 66]
    donnees = {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "slices": {}}
    for g in ("embb", "urllc", "mmtc", "best-effort"):
        a = agreger(groupes.get(g, []))
        if a is None:
            lignes.append("%-12s %-16s pas de rapport recu" % (g, DEMANDE[g]))
            donnees["slices"][g] = None
            continue
        extra = " (%d/%d capteurs)" % (a[3], len(groupes[g])) if g == "mmtc" else ""
        lignes.append("%-12s %-16s %-14.2f %-10.2f %.1f %%%s" % (g, DEMANDE[g], a[0], a[1], a[2], extra))
        donnees["slices"][g] = {"demande": DEMANDE[g], "recu": round(a[0], 2),
                                "gigue": round(a[1], 2), "pertes": round(a[2], 1)}
    if ping is not None:
        if ping["moyenne"] is None:
            lignes.append("Latence robot (urllc) : aucune reponse, pertes ping %.0f %%" % ping["pertes"])
        else:
            lignes.append("Latence robot (urllc) : moyenne %.1f ms, mediane %.1f ms, min %.1f, max %.1f, "
                          "1er ping %.1f ms, pertes ping %.0f %%"
                          % (ping["moyenne"], ping["mediane"], ping["min"], ping["max"],
                             ping["premier"], ping["pertes"]))
            lignes.append("  chaque ping (ms) : " + " ".join("%.0f" % r for r in ping["rtts"]))
        donnees["urllc_latence_ms"], donnees["urllc_ping_pertes"] = ping["moyenne"], ping["pertes"]
        donnees["urllc_ping"] = ping
    if files:
        noms = {0: "embb", 1: "urllc", 2: "mmtc", 3: "control", 4: "best-effort"}
        lignes += ["", "Files du goulot %s (compteurs tc, en-tetes compris)" % port_goulot,
                   "%-6s %-12s %-22s %s" % ("File", "Slice", "Debit fil (Mbit/s)", "Paquets rejetes")]
        for q in sorted(files):
            lignes.append("q%-5d %-12s %-22.2f %d" % (q, noms.get(q, "?"), files[q][0], files[q][1]))
        lignes.append("%-19s %-22.2f %d" % ("Total", sum(v[0] for v in files.values()),
                                             sum(v[1] for v in files.values())))
        donnees["files"] = {"q%d" % q: {"debit_fil": round(v[0], 2), "rejetes": v[1]}
                            for q, v in files.items()}
    texte = "\n".join(lignes) + "\n"
    print(texte)
    with open(os.path.join(HERE, "resultats.txt"), "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S") + texte + "\n")
    with open(os.path.join(HERE, "resultats_5g_%s.json" % etiquette), "w") as f:
        json.dump(donnees, f, indent=2)
    return donnees


# ----------------------------------------------------------------------
# Bonus (phase 8) : panne du lien s1-s2 pendant le trafic
# ----------------------------------------------------------------------
PANNE_INTERVALLE = 0.2      # un ping toutes les 0,2 s
PANNE_T_COUPURE = 10        # coupure du lien s1-s2 a t = 10 s
PANNE_T_RETOUR = 20         # retour a t = 20 s
PANNE_DUREE = 30


def rtts_par_seq(sortie):
    """Sortie de ping -> {numero icmp_seq: latence ms}."""
    return {int(m.group(1)): float(m.group(2))
            for m in re.finditer(r"icmp_seq=(\d+) .*?time=([\d.]+) ms", sortie)}


def mediane(valeurs):
    v = sorted(valeurs)
    if not v:
        return None
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def analyse_panne(rtts, n_envoyes, t_coupure, t_retour, intervalle=PANNE_INTERVALLE):
    """Decoupe les pings en 3 phases selon leur instant d'envoi ((seq - 1) x intervalle).
    Retourne {phase: (envoyes, recus, mediane ms)} et la plus longue coupure (s)."""
    phases = {"avant": [], "pendant": [], "apres": []}
    for seq in range(1, n_envoyes + 1):
        t = (seq - 1) * intervalle
        ph = "avant" if t < t_coupure else ("pendant" if t < t_retour else "apres")
        phases[ph].append(seq)
    res = {}
    for ph, seqs in phases.items():
        recus = [rtts[q] for q in seqs if q in rtts]
        res[ph] = (len(seqs), len(recus), mediane(recus))
    plus_longue, courante = 0, 0
    for seq in range(1, n_envoyes + 1):
        courante = courante + 1 if seq not in rtts else 0
        plus_longue = max(plus_longue, courante)
    return res, plus_longue * intervalle


def panne(net, ue_ips):
    """Ping du robot toutes les 0,2 s pendant 30 s, avec du trafic de fond ;
    lien s1-s2 coupe de t = 10 s a t = 20 s. Ryu doit rerouter l'urllc par s3."""
    robot = ue_ips.get("urllc", [None])[0]
    if robot is None:
        info("!!! Pas de robot (urllc) connecte : test de panne impossible\n")
        return None
    ran, srv, hbe = net.get("ran"), net.get("srv"), net.get("hbe")
    n = int(PANNE_DUREE / PANNE_INTERVALLE)
    info("\n*** Panne : ping du robot %s toutes les %.1f s pendant %d s ; lien s1-s2 coupe de "
         "t=%d s a t=%d s (trafic de fond : best-effort %s)\n"
         % (robot, PANNE_INTERVALLE, PANNE_DUREE, PANNE_T_COUPURE, PANNE_T_RETOUR, DEMANDE["best-effort"]))

    # Trafic de fond (le meme best-effort que la mesure)
    ran.cmd("iperf3 -s -B 10.0.0.1 -p %d -1 > /dev/null 2>&1 &" % PORT_BE)
    time.sleep(1)
    hbe.cmd("iperf3 -c 10.0.0.1 -p %d %s -t %d > /dev/null 2>&1 &"
            % (PORT_BE, _opts("best-effort"), PANNE_DUREE + 2))
    time.sleep(1)

    sortie_ping = "/tmp/mp5_panne_ping.txt"
    srv.cmd("rm -f %s; ping -i %s -c %d %s > %s 2>&1 &"
            % (sortie_ping, PANNE_INTERVALLE, n, robot, sortie_ping))
    t0 = time.time()
    time.sleep(max(0, t0 + PANNE_T_COUPURE - time.time()))
    net.configLinkStatus("s1", "s2", "down")
    info("*** t=%.1f s : lien s1-s2 COUPE\n" % (time.time() - t0))
    time.sleep(max(0, t0 + PANNE_T_RETOUR - time.time()))
    net.configLinkStatus("s1", "s2", "up")
    info("*** t=%.1f s : lien s1-s2 RETABLI\n" % (time.time() - t0))
    time.sleep(max(0, t0 + PANNE_DUREE + 3 - time.time()))
    for h in (ran, srv, hbe):
        h.cmd("pkill iperf3; pkill -f 'ping -i'")

    with open(sortie_ping) as f:
        rtts = rtts_par_seq(f.read())
    phases, coupure = analyse_panne(rtts, n, PANNE_T_COUPURE, PANNE_T_RETOUR)
    lignes = ["", "Resultats panne s1-s2 (ping srv -> robot %s, slice urllc)" % robot,
              "%-30s %-10s %-10s %s" % ("Phase", "Envoyes", "Recus", "Latence mediane"), "-" * 66]
    libelles = {"avant": "avant (chemin rapide s2)", "pendant": "pendant la panne (s3 attendu)",
                "apres": "apres retour du lien"}
    for ph in ("avant", "pendant", "apres"):
        env, rec, med = phases[ph]
        lignes.append("%-30s %-10d %-10d %s" % (libelles[ph], env, rec,
                                                "%.1f ms" % med if med is not None else "-"))
    lignes.append("Plus longue coupure : %.1f s (%d pings perdus au total sur %d)"
                  % (coupure, n - len(rtts), n))
    texte = "\n".join(lignes) + "\n"
    print(texte)
    with open(os.path.join(HERE, "resultats.txt"), "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S") + texte + "\n")
    donnees = {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "robot": robot,
               "phases": {ph: dict(zip(("envoyes", "recus", "mediane_ms"), v)) for ph, v in phases.items()},
               "plus_longue_coupure_s": coupure, "rtts": {str(k): v for k, v in sorted(rtts.items())}}
    with open(os.path.join(HERE, "resultats_5g_panne.json"), "w") as f:
        json.dump(donnees, f, indent=2)
    return donnees
