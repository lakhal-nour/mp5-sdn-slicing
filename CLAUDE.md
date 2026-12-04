# MP5 – Slicing SDN + 5G (contexte pour Claude Code)

Projet étudiant : montrer qu'un contrôleur SDN (Ryu) fait respecter des slices 5G
(Open5GS + UERANSIM) sur un réseau Mininet saturé. Répondre en français, simplement.

## Environnement
- VM Ubuntu 24.04 (VMware), Python 3.12. Dossier de travail : ~/sdn
- Ryu 4.34 dans Docker (image ryu-sdn, Python 3.9), lancé avec --network host, ~/sdn monté dans /app, OpenFlow 1.3 port 6653
- Mininet + Open vSwitch, iperf3
- Open5GS v2.8.0 (PPA), MongoDB 8.0, UERANSIM compilé dans ~/UERANSIM/build
- Docker met la politique iptables FORWARD à DROP : penser à `iptables -I FORWARD -i/-o ogstun -j ACCEPT`
- Mininet a besoin de sudo : me laisser lancer moi-même les commandes sudo longues (Mininet, Ryu) si je le demande

## Ordre de lancement (partie 1, toujours valable)
1. `sudo mn -c` puis `sudo ovs-vsctl --all destroy qos -- --all destroy queue`
2. Ryu : `docker run --rm --network host -e SLICING=1 -v ~/sdn:/app ryu-sdn ryu-manager slicing.py 2>&1 | tee ~/sdn/ryu.log`
3. Mininet : `sudo python3 topo.py ...`
Ne jamais lancer `sudo mn -c` après Ryu.

## Fichiers existants (partie 1 + étapes 1-2)
- topo.py (topologie partie 1 : hvid, hiot, hbe, srv ; losange s1-s2-s4 / s1-s3-s4 ; goulot s4-eth3 10 Mbit/s)
- qos.sh (3 files HTB en dur), slicing.py (Ryu, lit slices.json), slicing_v1.py (sauvegarde)
- slices.json, slice_config.py (validation, contrôle d'admission, classification par port, chemins)
- test_slices.py (12 tests), test_step2.py (15 tests) : `python3 test_slices.py`, `python3 test_step2.py`
- 5g/gen_5g_configs.py : génère les configs 5G dans ~/sdn/5g/ (cp/, upf/, ran/, add_subscribers.sh)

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

## Phases
1. Installation ✅  2. 5G seule hors Mininet ✅ (le ping vers Internet boucle sur une seule machine : normal)
3. Configs 5G (gen_5g_configs.py) ⏳  4. Nouvelle topo.py  5. slices.json v2 + slice_config.py + slicing.py
(classer par IP, gérer les IP des UE, slice control) + tests  6. Files HTB générées depuis slices.json
7. Lancer la 5G dans Mininet ; mesures 5G seule vs 5G + Ryu  8. Bonus : panne s2, refus d'admission

## Pièges
- Arrêter/désactiver les services systemd open5gs-* avant de lancer les copies dans Mininet.
- MongoDB à lancer dans l'hôte cp (dbpath séparé) ; add_subscribers.sh fait un reset : seulement dans cp.
- Chaque hôte UPF : créer ogstun, activer ip_forward. srv : routes vers 10.45/16, 10.46/16, 10.47/16 via les UPF.
- slicing.py ignore aujourd'hui les IP hors HOSTS : à corriger pour les IP des UE.
- NAT/iptables/sysctl ne survivent pas au redémarrage.
- Limites à écrire : pas de vraie radio, seul le sens descendant est garanti.
