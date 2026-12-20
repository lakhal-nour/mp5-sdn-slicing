# MP5 – Slicing SDN + 5G (contexte pour Claude Code)

Projet étudiant : montrer qu'un contrôleur SDN (Ryu) fait respecter des slices 5G
(Open5GS + UERANSIM) sur un réseau Mininet saturé. Répondre en français, simplement.

## Environnement
- VM Ubuntu 24.04 (VMware), Python 3.12. Dossier de travail : ~/sdn
- Ryu 4.34 dans Docker (image ryu-sdn, Python 3.9), lancé avec --network host, ~/sdn monté dans /app, OpenFlow 1.3 port 6653
- Mininet + Open vSwitch, iperf3
- Open5GS v2.8.0 (PPA), MongoDB 8.0, UERANSIM compilé dans ~/UERANSIM/build
- Docker met la politique iptables FORWARD à DROP (hôte racine) ; sans effet dans les hôtes Mininet (netns séparés)
- Mininet a besoin de sudo : me laisser lancer moi-même les commandes sudo longues (Mininet, Ryu) si je le demande

## Ordre de lancement (partie 2)
0. Après chaque redémarrage de la VM : `sudo systemctl stop 'open5gs-*' mongod` (services activés au boot)
1. `sudo mn -c` puis `sudo ovs-vsctl --all destroy qos -- --all destroy queue`
2. Ryu (terminal 1) : `docker run --rm --network host -e SLICING=1 -v ~/sdn:/app ryu-sdn ryu-manager slicing.py 2>&1 | tee ~/sdn/ryu.log`
   (`SLICING=0` pour la mesure « sans » ; `-e SLICES_FILE=/app/slices_refus.json` pour voir le refus d'admission)
3. Mininet (terminal 2) : `sudo python3 topo.py [seul | 5g | mesure5g avec|sans | panne5g]`
Ne jamais lancer `sudo mn -c` après Ryu (il tue ryu-manager). Partie 1 : `sudo ./run_demo.sh`.

## Fichiers
- **AVANCEMENT.md : document de suivi (phases, résultats, analyses, limites). À mettre à jour + commit à chaque étape.**
- topo.py (partie 2 : ran, srv, upf1-3, cp, hbe) ; topo_v1.py + slices_v1.json + qos.sh + run_demo.sh (partie 1)
- slices.json (v2 : hôtes, goulot s1 port 1, 5 slices) ; slices_refus.json (exemple refusé, minimums 11,5 > 10)
- slice_config.py : validation, contrôle d'admission, classification par IP puis port, localisation des IP d'UE,
  chemins, chemin de secours (candidate_paths, choose_path, port_links)
- slicing.py : Ryu, lit SLICES_FILE (hôtes, goulot, slices), proxy ARP, reroutage sur panne (PortStatus + cookie)
- qos_from_slices.py : files HTB générées depuis le fichier de slices (`--dry-run` sans sudo)
- API REST dans slicing.py (port 8080) : GET/PUT/DELETE /slices[/id], contrôle d'admission à chaud ;
  ovsdb_queues.py modifie les files par OVSDB (topo.py fait `set-manager ptcp:6640:127.0.0.1`) ; test_api.py
- Tableau de bord : http://127.0.0.1:8080/ (dashboard.html servi par Ryu), GET /stats ; Ryu demande les « queue
  stats » de s1 chaque seconde (queue_stats.py) ; courbes débit + rejets, chemin actuel par slice (SECOURS),
  liens, journal. Ne pas nommer un attribut `self.events` (réservé par Ryu).
- lancer_5g.py : 5G dans Mininet (MongoDB/abonnés/cœur dans cp, ogstun + UPF, gNB + 22 UE), mesures, test de panne
- 5g/gen_5g_configs.py → 5g/cp, upf, ran, add_subscribers.sh ; 5g/PHASE3.md ; 5g/run/ (db + logs, non commité)
- Tests (sans sudo, 233) : test_slices.py, test_step2.py, test_phase5.py … test_phase8.py, test_api.py, test_dashboard.py

## Principe de la partie 2
- Open5GS décide QUI est dans quelle slice (abonnement, S-NSSAI) et choisit l'UPF (par DNN).
- Ryu décide COMMENT le trafic traverse le réseau (chemin + file HTB). Il reconnaît la slice
  par l'IP de l'UPF (en-tête extérieur du tunnel GTP-U, UDP 2152), plus par le port applicatif.

## Plan d'adressage
ran (gNB + UE) 10.0.0.1 | srv 10.0.0.4 | upf1 10.0.0.11 | upf2 10.0.0.12 | upf3 10.0.0.13 |
cp 10.0.0.20 (AMF NGAP, SMF PFCP ; les autres NF en 127.0.0.x dans l'hôte cp) | hbe 10.0.0.30
PLMN 999/70, TAC 1, SD 000001.

## Topologie cible
Losange s1-s2-s4 / s1-s3-s4 inchangé. ran sur s1 par le goulot 10 Mbit/s (files HTB sur s1 -> ran,
sens descendant). upf1-3, cp, srv, hbe sur s4. Garder l'ancienne topo en topo_v1.py.

## Slices
| Slice | SST | DNN | Reconnue par | Chemin | File | Min |
|---|---|---|---|---|---|---|
| embb (vidéo, 1 téléphone) | 1 | embb | IP upf1, UE 10.45.0.0/16 | s3 | q0 | 6 Mbit/s |
| urllc (robot) | 2 | urllc | IP upf2, UE 10.46.0.0/16 | s2 rapide | q1 | 1 Mbit/s |
| mmtc (20 capteurs) | 3 | mmtc | IP upf3, UE 10.47.0.0/16 | s3 | q2 | 1 Mbit/s |
| control (signalisation N2) | - | - | IP cp | s2 | q3 | 0,5 Mbit/s |
| best-effort | - | - | tout le reste (hbe) | s3 | q4 | 1 Mbit/s |
Somme des minimums 9,5 <= 10 Mbit/s (contrôle d'admission).
Abonnés : 999700000000001 (embb), 999700000000002 (urllc), 999700000000101..120 (mmtc, nr-ue -n 20).

## Phases (état au 2026-12-04 : TOUTES TERMINÉES, détail dans AVANCEMENT.md)
1. Installation ✅  2. 5G seule hors Mininet ✅  3. Configs 5G ✅  4. topo.py ✅  5. Classification par IP ✅
6. Files HTB depuis slices.json ✅  7. 5G dans Mininet + mesures ✅  8. Bonus panne s2 + refus d'admission ✅
Résultat clé (mesure n°2, scénario embb 5,5M / urllc 0,6M / mmtc 20×20k / best-effort 20M) : avec slicing
0 % de pertes pour les 3 slices 5G (sans : 40 à 52 %) ; panne s1-s2 → coupure 0,2 s, reroutage par s3.
Compte rendu rédigé. Démo le 2026-12-26. Phase 9 (bonus) ✅ : API REST slices à chaud, testée dans Mininet (8 → 4 → 8 Mbit/s sans coupure).
Phase 10 (bonus) ✅ : tableau de bord web http://127.0.0.1:8080/, vérifié dans Mininet (panne s1-s2 avec la 5G).
Tag git demo-ok = version avant la phase 10. Dépôt GitHub public :
github.com/lakhal-nour/mp5-sdn-slicing.

## Pièges
- Arrêter/désactiver les services systemd open5gs-* avant de lancer les copies dans Mininet.
- MongoDB à lancer dans l'hôte cp (dbpath séparé) ; add_subscribers.sh fait un reset : seulement dans cp.
- Chaque hôte UPF : créer ogstun, activer ip_forward. srv : routes vers 10.45/16, 10.46/16, 10.47/16 via les UPF.
- Les files HTB garantissent un débit SUR LE FIL : le surcoût GTP-U (~86 o/paquet, × 1,9 pour 100 o) doit tenir
  dans les minimums (erreur de la mesure n°1).
- Dans un hôte Mininet, mongosh colore sa sortie : tester son code de retour, pas son texte.
- UERANSIM : un capteur rate parfois son démarrage (cellule « ACCEPTABLE », service limité), aléatoire.
- /tmp et 5g/run/ sont écrits par root (sudo) ; __pycache__ appartient à root : utiliser `python3 -B` pour les tests.
- Limites à écrire : pas de vraie radio, seul le sens descendant est garanti, isolation « douce » dans le transport,
  latence du robot sous charge ~80 ms (cause non localisée : file q1 ou traitement UERANSIM).
