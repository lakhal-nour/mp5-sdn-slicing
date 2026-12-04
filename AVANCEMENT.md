# MP5 – Slicing SDN + 5G : avancement

Mis à jour à chaque phase. Détails techniques : `CLAUDE.md` (contexte), `5g/PHASE3.md` (configs 5G).

## Tableau de bord

| # | Phase | État | Date |
|---|---|---|---|
| P1 | Partie 1 : slicing SDN (Ryu + Mininet + files HTB), mesures avec/sans | ✅ | 2026-11-27 |
| P1+ | Étapes 1-2 : slices dans `slices.json`, validation, contrôle d'admission, tests | ✅ | 2026-11-28 |
| 1 | Installation (Open5GS, UERANSIM, MongoDB) | ✅ | |
| 2 | 5G seule hors Mininet | ✅ | |
| 3 | Configurations 5G pour Mininet (`5g/gen_5g_configs.py`) | ✅ | 2026-12-04 |
| 4 | Nouvelle topologie `topo.py` (ran, upf1-3, cp, srv, hbe) | ✅ | 2026-12-04 |
| 5 | `slices.json` v2, classification par IP, IP des UE, slice control | ✅ vérifié dans Mininet | 2026-12-04 |
| 6 | Files HTB générées depuis `slices.json` | ✅ vérifié dans Mininet | 2026-12-04 |
| 7 | 5G dans Mininet ; mesures 5G seule vs 5G + Ryu | ⏳ scripts prêts, à lancer | 2026-12-04 |
| 8 | Bonus : panne de s2, refus d'admission | ⬜ | |

**Prochaine étape :** phase 7, mesures sous congestion : `mesure5g sans` (Ryu SLICING=0) puis `mesure5g avec` (SLICING=1).

## Topologie (partie 2)

```
                                  Ryu (contrôleur, hors Mininet)
                                  décide chemin + file pour chaque flux
                                     ¦  OpenFlow (port 6653)
            ┌------------------------┼---------------------┐
            ¦                        ¦                     ¦
                       ┌──── s2 ────┐        chemin RAPIDE (2 ms par lien)
                       │            │
  ┌──────┐  GOULOT     │            │                ┌── srv   10.0.0.4   serveur de mesure
  │ ran  │ 10 Mbit/s ┌─┴─┐        ┌─┴─┐              ├── upf1  10.0.0.11  UPF slice embb
  │10.0.0.1├─────────┤ s1├        ┤ s4├──────────────├── upf2  10.0.0.12  UPF slice urllc
  │gNB+UE│  ▲        └─┬─┘        └─┬─┘              ├── upf3  10.0.0.13  UPF slice mmtc
  └──────┘  │          │            │                ├── cp    10.0.0.20  AMF, SMF... + MongoDB
            │          └──── s3 ────┘                └── hbe   10.0.0.30  trafic parasite
            │                       chemin SECONDAIRE (10 ms par lien)
     5 files HTB ici
     (s1-eth1, sens s1 → ran)
```

- **ran** (gauche) : le « terrain » : gNB simulée + tous les terminaux (téléphone, robot, 20 capteurs).
- **s4** (droite) : le cœur 5G et « Internet » : UPF, plan de contrôle (cp), serveur, perturbateur (hbe).
- **Losange** s1–s2–s4 / s1–s3–s4 : deux chemins possibles ; Ryu choisit lequel pour chaque slice.
- **Goulot** s1 → ran (10 Mbit/s) : là où tout le monde se dispute la bande passante → les 5 files.

Exemple (sens descendant) : le téléphone (UE 10.45.0.2) regarde une vidéo venant de srv.

```
 srv ──► upf1 ════ tunnel GTP-U (UDP 2152) ════► ran ──► téléphone (10.45.0.2)
 10.0.0.4  10.0.0.11                             10.0.0.1
           └─ en-tête extérieur : « de 10.0.0.11 vers 10.0.0.1 »

 Ryu voit « source 10.0.0.11 = upf1 » → slice embb → chemin s4 → s3 → s1 → file q0 (6 Mbit/s garantis)
```

Open5GS décide **qui** est dans quelle slice (abonnement SST/DNN → UPF) ; Ryu décide **comment**
le trafic traverse le réseau (chemin + file), en reconnaissant l'UPF d'origine.

| Slice | Qui | Ryu la reconnaît par | Chemin | File sur le goulot |
|---|---|---|---|---|
| embb | téléphone (vidéo) | IP upf1 (ou UE 10.45.x.x) | s3 | q0 : 6 à 10 Mbit/s |
| urllc | robot | IP upf2 (ou UE 10.46.x.x) | **s2 rapide** | q1 : 1 à 2 Mbit/s |
| mmtc | 20 capteurs | IP upf3 (ou UE 10.47.x.x) | s3 | q2 : 1 à 2 Mbit/s |
| control | signalisation gNB ↔ AMF | IP cp | **s2 rapide** | q3 : 0,5 à 1 Mbit/s |
| best-effort | hbe (le perturbateur) | tout le reste | s3 | q4 : 1 à 3 Mbit/s |

## QoS ou slicing : quelle différence ?

**La QoS est un outil ; le slicing est une organisation de tout le réseau, qui utilise la QoS comme l'un de ses outils.**

- **QoS** : agit sur **un lien** ; trie les paquets dans des files et donne à chaque file un débit ou une
  priorité. Elle ne sait pas à qui appartient le trafic. Nos 5 files HTB sur `s1-eth1`, seules, c'est de la QoS.
- **Slicing** : découpe **tout le réseau de bout en bout** en réseaux logiques, chacun avec son identité,
  ses ressources réservées et ses règles. Dans ce projet, une slice c'est :

| Élément | Où | Rôle |
|---|---|---|
| Identité de la slice (SST, S-NSSAI) liée à l'abonnement | Open5GS | **qui** fait partie de la slice |
| UPF dédié + plage d'adresses dédiée | Open5GS (SMF) | cœur réseau séparé par slice |
| Reconnaissance de la slice par son UPF | Ryu | le transport sait à quelle slice appartient un paquet |
| **Chemin** propre (s2 ou s3) | Ryu | ressources séparées dans le réseau de transport |
| **File** réservée sur le goulot | OVS (HTB) | ← la QoS intervient ici |
| Contrôle d'admission (somme des min ≤ 10 Mbit/s) | `slice_config.py` | refuser une slice si les garanties ne peuvent pas toutes être tenues |

Dans nos mesures :
- **« sans »** (Ryu `SLICING=0`) : ni QoS ni slicing, une seule file pour tout le monde (réseau classique) ;
- **« avec »** (Ryu `SLICING=1`) : slicing complet, qui **s'appuie** sur la QoS au goulot et y ajoute
  l'identité 5G, des UPF séparés, des chemins séparés et le contrôle d'admission.

La comparaison montre « slicing contre rien » ; elle ne sépare pas la part due aux files (QoS) de celle due
au reste. Un 3e mode « QoS seule » (mêmes files, même chemin pour tous) permettrait de le faire : on
s'attendrait à ce que la QoS seule protège les **débits**, mais que seule le slicing améliore la **latence**
du robot (chemin rapide réservé). Non réalisé, piste d'amélioration.

**Limite :** isolation « douce » dans le transport : les slices partagent les liens, seule la file du goulot
leur réserve de la bande passante (un opérateur utiliserait des liens/VLAN dédiés, des réservations partout).

## Résultats

### Partie 1 – lien de 10 Mbit/s saturé (20 Mbit/s de best-effort), 15 s, mesures côté serveur

| Flux | Demandé | Sans slicing (2026-11-23) | Avec slicing (2026-11-27) |
|---|---|---|---|
| Vidéo | 6 Mbit/s | 1,96 Mbit/s – 64,8 % pertes | **5,99 Mbit/s – 0 % pertes** |
| IoT | 0,5 Mbit/s | 0,16 Mbit/s – 64,6 % pertes | **0,50 Mbit/s – 0 % pertes** |
| Best-effort | 20 Mbit/s | 7,18 Mbit/s – 61,4 % pertes | 2,75 Mbit/s – 82,6 % pertes |

Étape 2 (slices lues dans `slices.json`, 2026-11-28) : vidéo 5,99 / IoT 0,50 / best-effort 2,78 Mbit/s,
identique à la partie 1 → la configuration par fichier ne change pas le comportement.

**Conclusion partie 1 :** sans slicing tout le monde perd ~65 % ; avec slicing, vidéo et IoT
obtiennent exactement leur débit, le best-effort absorbe la congestion.

### Partie 2 – 5G (à venir, phase 7)

| Slice | Sans Ryu | Avec Ryu |
|---|---|---|
| embb | | |
| urllc | | |
| mmtc | | |

## Journal

### Phase 3 – Configurations 5G (2026-12-04)
- `5g/gen_5g_configs.py` génère 11 fichiers : `cp/` (amf, smf, nssf), `upf/` (upf1-3), `ran/` (gnb, ue-embb, ue-urllc, ue-mmtc), `add_subscribers.sh` (22 abonnés).
- Vérifié : diff avec `/etc/open5gs` (seuls adresses, S-NSSAI, sessions/DNN, UPF changent) ; champs UERANSIM identiques aux originaux ; cohérence PLMN 999/70, TAC 1, SST 1/2/3 + SD 000001, DNN ↔ UPF ↔ plage d'adresses.
- Correction : le comptage final de `add_subscribers.sh` aurait affiché 20 au lieu de 22 (limite d'affichage de mongosh) → `countDocuments()`.

### Phase 4 – Topologie (2026-12-04)
- Ancienne topologie sauvegardée dans `topo_v1.py` ; `run_demo.sh` l'utilise.
- `topo.py` : ran sur s1-eth1 (goulot) ; srv, upf1-3, cp, hbe sur s4-eth3 à s4-eth8. MAC = dernier octet de l'IP.
  Prépare les hôtes : ip_forward dans les UPF, routes de srv vers les UE via les UPF, `lo` dans cp.
- Mode `sudo python3 topo.py seul` (sans contrôleur, lien s1-s3 coupé pour éviter la boucle).
- Test : pingAll sans contrôleur → 0 % de pertes ✅.

### Phase 5 – Contrôleur (2026-12-04)
- `slices.json` v2 : 5 slices (embb, urllc, mmtc, control, best-effort), minimums 9,5 ≤ 10 Mbit/s, + hôtes et goulot (s1 port 1).
- `slices_v1.json` : configuration de la partie 1 (+ hôtes, goulot s4 port 3) ; `run_demo.sh` la passe à Ryu (`SLICES_FILE`).
- `slice_config.py` : classification par IP (UPF, cp, plage des UE) puis port ; IP d'UE → UPF qui sert sa plage ; validation renforcée.
- `slicing.py` : plus d'hôtes en dur, tout est lu dans le fichier de slices.
- Tests : `test_slices.py` 12/12, `test_step2.py` 15/15, `test_phase5.py` 38/38 ✅.
- Vérifié dans Mininet avec Ryu : pingAll 0 % (7 hôtes, classement et chemins installés par Ryu, proxy ARP) ✅.

### Phase 6 – Files HTB (2026-12-04)
- `qos_from_slices.py` : lit et valide le fichier de slices, crée une file HTB par slice sur le port du goulot
  (`s1-eth1`), plafond 10 Mbit/s ; `--dry-run` affiche la commande sans rien créer.
- Files créées : q0 embb 6-10, q1 urllc 1-2, q2 mmtc 1-2, q3 control 0,5-1, q4 best-effort 1-3 Mbit/s.
- `topo.py` l'appelle à la place de `qos.sh` (port lu dans `slices.json`). `qos.sh` et `topo_v1.py` inchangés.
- Avec `slices_v1.json`, le générateur reproduit exactement `qos.sh` (s4-eth3, 3 files).
- Tests : 12/12, 15/15, 38/38, `test_phase6.py` 13/13 ✅.
- Vérifié dans Mininet : « 5 files creees sur s1-eth1 », `ovs-vsctl list queue` montre 5 files ✅.
- Ce que ça ne prouve pas encore : la garantie de débit (lien non saturé par un ping) ni le vrai trafic 5G → phase 7.
- Problème rencontré : `list queue` vide et « Unable to contact the remote controller » → Ryu avait été tué par
  un `sudo mn -c` lancé après lui. Solution : nettoyer d'abord, puis lancer Ryu, puis `topo.py`.

### Phase 7 – 5G dans Mininet (en cours, 2026-12-04)
- `lancer_5g.py` : démarre dans cp MongoDB (base séparée `5g/run/db`), les abonnés et le cœur
  (NRF, SCP, AUSF, UDM, UDR, PCF, BSF, NSSF, AMF, SMF) ; dans upf1-3 `ogstun` + UPF ; dans ran la gNB
  puis les UE (1 + 1 + 20). Vérifie PFCP SMF↔UPF, NG Setup gNB↔AMF, et l'adresse de chaque UE.
  Logs dans `5g/run/logs/` (non commités). Arrête seulement les processus qu'il a lancés.
- `topo.py` : modes `5g` (5G + invite mininet>) et `mesure5g avec|sans` ; refuse de démarrer si les
  services systemd open5gs/mongod tournent encore.
- Scénario de mesure (sens descendant, 20 s, goulot 10 Mbit/s) : embb srv→téléphone 6 Mbit/s,
  urllc srv→robot 1 Mbit/s + ping (latence), mmtc srv→20 capteurs 40 kbit/s chacun,
  best-effort hbe→ran 20 Mbit/s. « sans » = Ryu `SLICING=0` (même routage, pas de files ni chemins par slice).
- Tests : `test_phase7.py` 43/43 ✅ (adresses des UE, ping, iperf3, scénario, fichiers présents, MongoDB prêt).
- 1er lancement (2026-12-04) : topologie, Ryu, 5 files et pingAll 0 % OK ; arrêt sur « MongoDB ne démarre pas ».
  Cause : MongoDB était prêt en 1 s, mais dans un hôte Mininet (pseudo-terminal) mongosh colore sa réponse
  et le test « la sortie finit par 1 » échouait. Correction : on lit le code de retour de mongosh (RC=0).
- 2e lancement (2026-12-04, Ryu SLICING=1, `topo.py 5g`) ✅ : 22 abonnés inscrits, PFCP SMF↔3 UPF OK,
  NG Setup gNB↔AMF OK, **21/22 terminaux connectés** (embb 10.45.0.2, urllc 10.46.0.2, mmtc 19/20 en 10.47.0.x).
  Le capteur IMSI …115 est resté en « service limité » : il a classé l'antenne « acceptable » au lieu de
  « convenable » (course au démarrage de UERANSIM, 1 cas sur 22), pas une erreur de configuration.
- Ping de bout en bout srv → UPF → tunnel GTP-U → ran → terminal, 0 % de pertes :

  | Terminal | Slice | Chemin (Ryu) | 1er ping | Pings suivants | Moyenne (3 pings) |
  |---|---|---|---|---|---|
  | téléphone 10.45.0.2 | embb | s3 (10 ms/lien) | 85,1 ms | 50,9 / 44,8 ms | 60,3 ms |
  | robot 10.46.0.2 | urllc | s2 rapide (2 ms/lien) | 37,1 ms | 22,2 / 14,5 ms | 24,6 ms |

  → Ryu reconnaît la slice par l'UPF d'origine et envoie l'urllc par le chemin rapide (théorie : 4 × 10 ms
  ≈ 40 ms contre 4 × 2 ms ≈ 8 ms, plus le traitement 5G). Le 1er ping est plus lent : installation des règles par Ryu.
  Lien non saturé : la garantie de débit n'est pas encore testée.
- Reste à faire : `mesure5g sans` (Ryu SLICING=0) puis `mesure5g avec` (SLICING=1).

## Comment relancer

Partie 1 : `sudo ./run_demo.sh` (topo_v1.py + slices_v1.json, mesures avec et sans slicing).

Partie 2 (ordre à respecter, ne jamais lancer `sudo mn -c` après Ryu) :
```
sudo mn -c
sudo ovs-vsctl --all destroy qos -- --all destroy queue
docker run --rm --network host -e SLICING=1 -v ~/sdn:/app ryu-sdn ryu-manager slicing.py 2>&1 | tee ~/sdn/ryu.log
sudo python3 topo.py          # ou : sudo python3 topo.py seul (sans Ryu)
```
Partie 2 avec la 5G (à chaque séance, avant le reste) : `sudo systemctl stop 'open5gs-*' mongod`, puis
nettoyage → Ryu (`-e SLICING=1` ou `0`) → `sudo python3 topo.py 5g` ou `sudo python3 topo.py mesure5g avec|sans`.

Tests (sans sudo) : `python3 test_slices.py && python3 test_step2.py && python3 test_phase5.py && python3 test_phase6.py && python3 test_phase7.py`

Voir les files sans les créer : `python3 qos_from_slices.py --dry-run`

## Limites (à écrire dans le rapport)
- Pas de vraie radio (UERANSIM simule gNB et UE).
- Seul le sens descendant (vers ran) est garanti par les files HTB.
- NAT, iptables et sysctl ne survivent pas au redémarrage.
- Isolation « douce » dans le transport (liens partagés, seule la file du goulot réserve du débit).
- La comparaison « sans / avec » ne sépare pas l'effet de la QoS seule de celui du slicing complet.
