"""Tests du tableau de bord : calcul des débits par file, routes, page.
Usage : python3 -B test_dashboard.py   (sans sudo, sans Ryu)"""
import re

from queue_stats import QueueRates

ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("OK   " if cond else "ECHEC"), name)
    ok += cond
    fail += (not cond)


# ---------------------------------------------------------------- débits depuis les compteurs
r = QueueRates()
check("1re mesure : pas encore de débit", r.update({0: (1000000, 0)}, 100.0) is None)
p = r.update({0: (2000000, 50)}, 101.0)
check("1 000 000 octets en 1 s = 8 Mbit/s", p["mbps"][0] == 8.0)
check("50 rejets en 1 s = 50 paquets/s", p["drops"][0] == 50.0)
check("instant du point", p["t"] == 101.0)
p = r.update({0: (2500000, 50)}, 103.0)
check("500 000 octets en 2 s = 2 Mbit/s", p["mbps"][0] == 2.0 and p["drops"][0] == 0.0)
check("même instant : pas de point", r.update({0: (2600000, 50)}, 103.0) is None)
check("compteurs remis à zéro (files recréées) : point ignoré", r.update({0: (100, 0)}, 104.0) is None)
p = r.update({0: (125100, 0)}, 105.0)
check("puis reprise normale (1 Mbit/s)", p["mbps"][0] == 1.0)
r2 = QueueRates()
r2.update({0: (0, 0), 4: (0, 0)}, 0.0)
p = r2.update({0: (1000000, 0), 4: (250000, 300)}, 1.0)
check("plusieurs files : embb 8 Mbit/s, best-effort 2 Mbit/s", p["mbps"] == {0: 8.0, 4: 2.0})
p = r2.update({0: (2000000, 0), 1: (500, 0)}, 2.0)
check("nouvelle file : pas de débit à sa 1re mesure", 1 not in p["mbps"] and p["mbps"][0] == 8.0)

# ---------------------------------------------------------------- slicing.py
src = open("slicing.py").read()
check("slicing.py : demande les stats des files (OpenFlow queue stats)",
      "OFPQueueStatsRequest" in src and "EventOFPQueueStatsReply" in src)
check("slicing.py : routes / et /stats", '"/stats"' in src and '@route("dashboard", "/"' in src)
check("slicing.py : n'écrase pas self.events (file interne de Ryu)",
      re.search(r"self\.events\s*=", src) is None)
check("slicing.py : journal des pannes, refus et changements",
      all('self.event("%s"' % k in src for k in ("panne", "retour", "refus", "api")))
check("slicing.py : ne garde que les compteurs du port goulot", "st.port_no == self.qos_port" in src)

check("slicing.py : retient le chemin réel de chaque slice (normal ou secours)",
      "self.slice_paths[slice_name]" in src and '"backup": repli' in src)
check("slicing.py : chemins oubliés après une panne (recalculés au paquet suivant)",
      "self.slice_paths.clear()" in src.split("def flush_flows")[1].split("def ")[0])
check("slicing.py : chemin écrit depuis s1 (s1-s3-s4, même pour s4 -> s1)",
      "path if path[0] < path[-1] else path[::-1]" in src)
check("slicing.py : /stats renvoie les chemins", '"slice_paths": self.slice_paths' in src)
check("slicing.py : demande avant le goulot (port stats de s4, octets recus)",
      "OFPPortStatsRequest" in src and "EventOFPPortStatsReply" in src and ".rx_bytes" in src)
check("slicing.py : demande ajoutee au point seulement si recente", 'point["demand"] = dict(self.demand)' in src
      and "point[\"t\"] - self.demand_t < 2 * STATS_PERIOD" in src)
import slice_config  # noqa: E402
_cfg = slice_config.load("slices.json")
check("ports d'entree : embb par upf1 (s4 port 4), urllc upf2, mmtc upf3, control cp ; pas best-effort",
      slice_config.entry_ports(_cfg) == {0: (4, 4), 1: (4, 5), 2: (4, 6), 3: (4, 7)})

# ---------------------------------------------------------------- page
page = open("dashboard.html").read()
check("page : lit /stats chaque seconde", 'fetch("/stats"' in page and "setInterval(rafraichir" in page)
check("page : boutons qui appellent l'API (PUT et DELETE)",
      'method: "PUT"' in page and 'method: "DELETE"' in page)
check("page : aucune ressource externe (marche sans Internet)",
      re.search(r'(src|href)\s*=\s*"https?://', page) is None and "cdn" not in page.lower())
check("page : textes du serveur échappés (esc)", "esc(ev.text)" in page and "esc(sl.description" in page)
check("page : 5 couleurs de slices définies", all("--s%d:" % i in page for i in range(5)))
check("page : deux graphes (débit et rejets) avec le même code",
      'champ: "mbps"' in page and 'champ: "drops"' in page and 'id="graphe-rejets"' in page)
check("page : colonne chemin actuel avec mention SECOURS", "(SECOURS)" in page and "slice_paths" in page)
check("page : étiquettes gardées dans le cadre", "Math.max(m.h, Math.min(etiquettes[k].y, plafond))" in page)

check("page : carte ML qui lit l'agent (port 8081, /ml/state)",
      ":8081/ml" in page and 'ML_URL + "/state"' in page and 'id="graphe-ml"' in page)
check("page : prévision tracée à l'instant visé (t + horizon)", "[p.t + hz, p.prevision]" in page)
check("page : boutons de mode (POST /ml/mode)", 'ML_URL + "/mode", {method: "POST"' in page)
check("page : agent absent signalé sans casser le reste", "ml = null;" in page and "non lancé" in page)
check("page : décisions de l'agent échappées", "esc(x.texte)" in page)
agent = open("ml/agent.py").read()
check("agent : CORS pour le tableau de bord", "Access-Control-Allow-Origin" in agent)

print(f"\n{ok} réussis, {fail} échoués")
raise SystemExit(1 if fail else 0)
