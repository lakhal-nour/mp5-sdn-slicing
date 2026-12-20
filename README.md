# MP5 – Slicing SDN + 5G

Projet étudiant : montrer qu'un **contrôleur SDN (Ryu)** fait respecter des **slices 5G** (Open5GS + UERANSIM)
sur un réseau **Mininet saturé**.

- **Open5GS** décide **qui** est dans quelle slice (abonnement, S-NSSAI) et choisit l'UPF de chaque slice.
- **Ryu** décide **comment** le trafic traverse le réseau : il reconnaît la slice d'un flux (par l'IP de son UPF,
  en-tête extérieur du tunnel GTP-U), lui donne un **chemin** et une **file HTB** avec un débit garanti sur le
  lien goulot.

Le suivi détaillé (phases, mesures, analyses, limites) est dans **[AVANCEMENT.md](AVANCEMENT.md)**.

## Résultats clés

Goulot de 10 Mbit/s saturé par 20 Mbit/s de best-effort, 22 terminaux 5G (mesure du 2026-12-04, reproduite
les 06/12, 07/12 et 14/12) :

| Slice | Demandé | Sans slicing | Avec slicing |
|---|---|---|---|
| embb (téléphone, vidéo) | 5,5 Mbit/s | 2,54 Mbit/s – 51,6 % pertes | **5,38 Mbit/s – 0 % pertes** |
| urllc (robot) | 0,6 Mbit/s | 0,28 Mbit/s – 50,5 % pertes | **0,59 Mbit/s – 0 % pertes** |
| mmtc (20 capteurs) | 20 × 20 kbit/s | 0,23 Mbit/s – 40,1 % pertes | **0,40 Mbit/s – 0 % pertes** |
| best-effort | 20 Mbit/s | 6,28 Mbit/s – 67,3 % pertes | 2,02 Mbit/s – 87,9 % pertes |

- **Avec slicing, les 3 slices 5G n'ont aucune perte** ; seul le best-effort absorbe la congestion.
- **Panne du lien s1-s2** : le robot est rerouté par s3 en **0,2 s** au plus (latence ~11 → ~43 ms), puis revient.
- **API REST** : le débit d'une slice se change à chaud (vidéo 8 → 4 → 8 Mbit/s) **sans coupure** du flux.
- **Contrôle d'admission** : une configuration ou une demande dont la somme des minimums dépasse 10 Mbit/s est refusée.

## Réseau (partie 2)

```
                                    +-- s2 --+     chemin rapide (2 ms par lien)
 ran 10.0.0.1 ==[goulot 10 Mbit/s]== s1        s4 -- srv 10.0.0.4, upf1 .11, upf2 .12, upf3 .13,
 (gNB + 22 terminaux)               +-- s3 --+     chemin secondaire (10 ms par lien)   cp .20, hbe .30
```

| Slice | SST | Reconnue par | Chemin | File | Min garanti |
|---|---|---|---|---|---|
| embb (vidéo, 1 téléphone) | 1 | IP upf1, UE 10.45.0.0/16 | s3 | q0 | 6 Mbit/s |
| urllc (robot) | 2 | IP upf2, UE 10.46.0.0/16 | s2 (rapide) | q1 | 1 Mbit/s |
| mmtc (20 capteurs) | 3 | IP upf3, UE 10.47.0.0/16 | s3 | q2 | 1 Mbit/s |
| control (signalisation N2) | – | IP cp | s2 | q3 | 0,5 Mbit/s |
| best-effort | – | tout le reste (hbe) | s3 | q4 | 1 Mbit/s |

Somme des minimums : 9,5 ≤ 10 Mbit/s. Les files HTB sont sur s1, vers ran (sens descendant).

## Installation (une seule fois)

```bash
sudo apt update
sudo apt install -y mininet openvswitch-switch iperf3 docker.io
sudo systemctl enable --now openvswitch-switch
sudo usermod -aG docker $USER          # puis se déconnecter / reconnecter
cd ~/sdn && docker build -t ryu-sdn .   # Ryu 4.34 dans Docker (Python 3.9)
```
Pour la 5G : Open5GS v2.8 (PPA), MongoDB, et UERANSIM compilé dans `~/UERANSIM/build`. Les configurations 5G
sont générées par `python3 5g/gen_5g_configs.py` (détails dans `5g/PHASE3.md`).

## Lancement (partie 2)

**Une fois après chaque démarrage de la machine** (les services 5G se lancent tout seuls) :
```bash
sudo systemctl stop 'open5gs-*' mongod
```

**1. Nettoyer, toujours AVANT de lancer Ryu** (`sudo mn -c` arrête aussi Ryu) :
```bash
sudo mn -c
sudo ovs-vsctl --all destroy qos -- --all destroy queue
```

**2. Terminal 1, le contrôleur** (`SLICING=0` pour la mesure « sans slicing ») :
```bash
docker run --rm --network host -e SLICING=1 -v ~/sdn:/app ryu-sdn ryu-manager slicing.py 2>&1 | tee ~/sdn/ryu.log
```

**3. Terminal 2, le réseau** :

| Commande | Effet |
|---|---|
| `sudo python3 topo.py` | réseau + invite `mininet>` (sans la 5G) |
| `sudo python3 topo.py 5g` | réseau + 5G (cœur, 3 UPF, gNB, 22 terminaux) + invite `mininet>` |
| `sudo python3 topo.py mesure5g avec` | 5G + mesure automatique des slices sous congestion (`sans` avec Ryu `SLICING=0`) |
| `sudo python3 topo.py panne5g` | 5G + coupure du lien s1-s2 pendant 10 s, mesure du reroutage du robot |
| `sudo python3 topo.py seul` | réseau sans contrôleur (switches classiques) |

Les résultats des mesures s'ajoutent dans `resultats.txt`.

**Refus d'admission** : `python3 qos_from_slices.py slices_refus.json --dry-run`, ou Ryu lancé avec
`-e SLICES_FILE=/app/slices_refus.json` (le contrôleur refuse de démarrer).

## Tableau de bord et API REST

Avec Ryu et `topo.py` lancés, ouvrir **http://127.0.0.1:8080/** dans un navigateur. La page, servie par Ryu et
rafraîchie chaque seconde, montre :
- le débit et les paquets rejetés de chaque slice sur le goulot ;
- le tableau des slices (débits garantis, chemin actuel, `SECOURS` pendant une panne), avec des boutons pour les modifier ;
- l'état des liens et le journal du contrôleur ;
- si l'agent ML tourne : la demande de la vidéo, sa prévision à 5 s et le débit garanti (boutons statique / réactif / ML).

Ryu obtient ces chiffres en demandant chaque seconde à s1 les compteurs de ses files (message OpenFlow
« queue stats »).

L'API REST (port 8080) permet de gérer les slices à chaud :

```bash
curl localhost:8080/slices                                                    # liste
curl -X PUT -d '{"min_mbps": 4, "max_mbps": 4}' localhost:8080/slices/embb    # modifier
curl -X DELETE localhost:8080/slices/mmtc                                     # supprimer (trafic -> best-effort)
```
Chaque demande repasse le contrôle d'admission. Les débits sont changés dans la file HTB existante par **OVSDB**,
le protocole de configuration d'Open vSwitch (OpenFlow choisit la file d'un paquet, OVSDB règle le débit de la
file) : le trafic n'est pas coupé. Les changements restent en mémoire, `slices.json` n'est pas modifié.

## Bonus : agent ML qui anticipe la demande (branche `ml`)

**Idée** : au lieu de garder des débits garantis fixes, un agent **prévoit la demande de la vidéo 5 s à l'avance**
(Random Forest, scikit-learn) et ajuste les slices **avant** la congestion.

```
Ryu  --GET /stats-->  agent ML  --prévision à 5 s-->  PUT /slices/...  -->  Ryu (contrôle d'admission)  -->  files HTB
```

- L'agent passe par **la même API REST** qu'un opérateur humain : le contrôle d'admission de Ryu reste le garde-fou.
- À la pointe, la vidéo prend la marge libre, puis la part du best-effort, puis un peu des capteurs.
  **Le robot (urllc) et la signalisation ne sont jamais touchés.**
- Ryu mesure la demande **avant le goulot** (octets reçus de upf1 par s4), et non à la sortie de la file :
  les paquets qui attendent dans la file ne faussent plus la mesure.

### Résultat : la même journée de trafic, trois façons de gérer les slices

![Comparaison statique / réactif / ML](ml/figures/comparaison_essais.png)

| Mode | Ce qu'il fait | Pertes vidéo (pointe) | Délai vidéo (pointe) | Pertes robot | Best-effort à la pointe |
|---|---|---|---|---|---|
| statique | rien : débits de `slices.json` | 10,8 % | 1 567 ms | 0 % | 1,20 Mbit/s |
| réactif | règle simple : suit la demande mesurée **maintenant** | **0 %** | 234 ms | 0 % | 0,22 Mbit/s |
| **ML** | suit la demande **prévue dans 5 s** | **0 %** | **67 ms** | 0 % | 0,23 Mbit/s |

Journée de test n° 100 (jamais vue à l'entraînement) ; résultat reproduit deux jours de suite (le 19/12 : 60 ms
contre 191 ms).

**Ce qu'il faut retenir**
1. **Sans agent**, la vidéo perd 10,8 % de ses paquets à la pointe et attend plus d'une seconde.
2. **Avec un agent** (réactif ou ML), plus aucune perte ; le best-effort paie, comme prévu.
3. **Le ML anticipe** : il augmente la vidéo **avant** que la file se remplisse, d'où un délai **3,5 fois plus bas**
   que la règle réactive.

La figure seconde par seconde est dans [`ml/figures/essais.png`](ml/figures/essais.png).

### Le modèle

30 journées de trafic simulées (≈ 5 000 exemples) ; entrée = demande des 10 dernières secondes, sortie = demande
5 s plus tard. Erreur moyenne de la prévision (Mbit/s), toujours testée sur une journée jamais vue :

| Méthode | Total | Montée | Descente |
|---|---|---|---|
| naïve (« rien ne change ») | 0,55 | 1,36 | 1,52 |
| tendance (prolonger la droite) | 0,42 | 0,66 | 0,80 |
| régression linéaire | 0,40 | 0,55 | 0,65 |
| **Random Forest** | **0,25** | **0,42** | **0,46** |

Mesurer la demande avant le goulot a divisé l'erreur par 2,7 (0,68 → 0,25).

**Limites** : un seul type de journée (montée, pointe, descente) ; quand la vidéo demande plus que ce que le
goulot peut lui donner (~8,3 Mbit/s sur le fil contre 7,5 garantis au maximum), le délai monte dans tous les modes.

**Données et résultats dans le dépôt** (pour relire ou refaire sans relancer Mininet) :

| Chemin | Contenu |
|---|---|
| `ml/runs/collecte2/j1` … `j30` | Mesures brutes des 30 journées d'entraînement (profil voulu, `stats.csv` de Ryu, envoyés / reçus) |
| `ml/donnees/exemples_collecte2.csv` | Le dataset : 4 980 exemples (10 mesures → demande 5 s plus tard) |
| `ml/resultats_modele.json` | Erreurs des 4 méthodes, importance des entrées |
| `ml/runs/essai_statique`, `essai_reactif`, `essai_ml` | Mesures brutes des 3 essais de la journée 100 |
| `ml/resultats_essais.json` | Le tableau de comparaison (lu par `figure_comparaison.py`) |

Le modèle (`ml/modele_foret.pkl`, 7 Mo) n'est pas dans le dépôt : il se recrée à l'identique (graine fixe) en
environ 1 min.

**Refaire à partir des données du dépôt** (sans Mininet ni sudo) :
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-ml.txt
python3 -B ml/collecte.py ml/runs/collecte2                              # dataset depuis les mesures brutes
.venv/bin/python -B ml/entrainer.py ml/donnees/exemples_collecte2.csv     # tableau d'erreurs + modèle + figures
.venv/bin/python -B ml/comparer.py 100 && .venv/bin/python -B ml/figure_comparaison.py   # tableau + figure des essais
```

**Tout refaire avec Mininet** (5G, Ryu lancé avec `SLICING=1`, Firefox fermé) : collecte
`sudo python3 topo.py ml5g collecte2 30 1`, puis pour chaque mode (Ryu relancé à chaque fois)
`.venv/bin/python -B ml/agent.py --mode statique|reactif|ml` et `sudo python3 topo.py ml5g essai_<mode> 1 100`.

**Lancer** (Ryu lancé, sans sudo) : `.venv/bin/python -B ml/agent.py --mode ml`, puis
`sudo python3 topo.py ml5g <nom> 1 100`. Comparer : `.venv/bin/python -B ml/comparer.py 100`, puis
`.venv/bin/python -B ml/figure_comparaison.py`. Détails dans [AVANCEMENT.md](AVANCEMENT.md) (phases 11 et 12).

## Fichiers

| Fichier | Rôle |
|---|---|
| `slices.json` | Les 5 slices (critère, chemin, file, débits min / max), les hôtes et le goulot |
| `slice_config.py` | Lecture, validation, contrôle d'admission, classification, choix du chemin (avec secours), modification à chaud |
| `slicing.py` | Contrôleur Ryu : packet-in, règles OpenFlow, choix de file, proxy ARP, pannes, API REST, statistiques |
| `ovsdb_queues.py` | Client OVSDB : modifie à chaud les débits des files HTB |
| `queue_stats.py` | Débit et paquets rejetés de chaque slice à partir des compteurs des files |
| `dashboard.html` | Page du tableau de bord |
| `qos_from_slices.py` | Crée les files HTB à partir de `slices.json` (`--dry-run` pour afficher sans créer) |
| `topo.py` | Topologie Mininet de la partie 2 et ses modes (5g, mesure5g, panne5g) |
| `lancer_5g.py` | Démarre et vérifie MongoDB, le cœur 5G, les UPF, la gNB et les terminaux ; mesures et test de panne |
| `5g/` | Configurations Open5GS / UERANSIM générées (`gen_5g_configs.py`), abonnés (`add_subscribers.sh`) |
| `slices_refus.json` | Exemple de configuration refusée (minimums 11,5 > 10 Mbit/s) |
| `AVANCEMENT.md` | Suivi du projet : phases, résultats, analyses, limites |
| `resultats.txt` | Sorties brutes de toutes les mesures |
| `test_*.py` | 236 tests sans sudo |
| `requirements-ml.txt` | Bibliothèques Python de la partie ML (versions exactes) |
| `ml/` | Partie ML : trafic (`trafic.py`, `journee.py`), collecte, modèle (`modele.py`, `entrainer.py`), agent, comparaison, figures |
| `topo_v1.py`, `slices_v1.json`, `slicing_v1.py`, `qos.sh`, `run_demo.sh`, `rapport.py`, `rapport.md` | Partie 1 (voir plus bas) |

## Tests (sans sudo)

```bash
for t in test_slices test_step2 test_phase5 test_phase6 test_phase7 test_phase8 test_api test_dashboard; do
    python3 -B $t.py | tail -1
done
```
236 tests : 12 + 15 + 38 + 13 + 59 + 24 + 39 (API) + 36 (tableau de bord), tous réussis.
L'option `-B` évite d'écrire dans `__pycache__` (qui appartient à root après un lancement avec sudo).

## Partie 1 (première version, sans la 5G)

Trois hôtes (vidéo, IoT, best-effort) vers un serveur, slices reconnues par port (5004 vidéo, 1883 IoT), files
sur le lien vers le serveur. Résultat : sans slicing tout le monde perd ~65 % ; avec slicing, la vidéo obtient
5,99 Mbit/s et l'IoT 0,50 Mbit/s sans perte.

```bash
cd ~/sdn && sudo ./run_demo.sh      # test avec puis sans slicing, journaux dans logs/, rapport dans rapport.md
```

## Limites

- Pas de vraie radio : UERANSIM simule la gNB et les terminaux.
- Seul le sens descendant (vers ran) est garanti par les files HTB.
- Isolation « douce » dans le transport : liens partagés, seule la file du goulot réserve du débit.
- Les garanties HTB s'appliquent sur le fil : le surcoût GTP-U (jusqu'à × 1,9 pour les petits paquets) doit être
  prévu dans les minimums.
- Latence du robot sous charge variable (70 à 95 ms, et ~600 ms le 14/12 avec le tableau de bord ouvert) :
  cause non localisée (voir `AVANCEMENT.md`).
- API REST sans authentification (prévue pour un usage local) ; changements non sauvegardés dans le fichier.
