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
| 7 | 5G dans Mininet ; mesures 5G seule vs 5G + Ryu | ✅ mesure n°2 (2 points ouverts) | 2026-12-04 |
| 8 | Bonus : panne de s2, refus d'admission | ✅ | 2026-12-04 |
| 9 | Bonus : API REST pour modifier / supprimer une slice à chaud | ✅ vérifié dans Mininet (sans coupure) | 2026-12-14 |
| 10 | Bonus : tableau de bord web en direct (débit, rejets, chemin actuel, liens, journal, boutons) | ✅ vérifié dans Mininet (panne s1-s2 avec la 5G) | 2026-12-14 |

**Prochaine étape :** préparer et répéter la démo du 26 décembre (captures avec / sans slicing sur le tableau de bord).
Le compte rendu est rédigé. Étiquette git `demo-ok` = version qui marchait avant le tableau de bord.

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

### Partie 2 – 5G, mesure n°2 : résultat principal (2026-12-04)

Scénario ajusté au surcoût GTP-U (chaque slice 5G tient dans son minimum sur le fil). Sens descendant, 20 s,
goulot 10 Mbit/s, 22/22 terminaux. « sans » = Ryu `SLICING=0`, « avec » = `SLICING=1`.

| Slice | Demandé | Sans slicing | Avec slicing |
|---|---|---|---|
| embb (téléphone) | 5,5 Mbit/s | 2,54 Mbit/s – 51,6 % pertes | **5,38 Mbit/s – 0,0 % pertes** |
| urllc (robot) | 0,6 Mbit/s | 0,28 Mbit/s – 50,5 % pertes | **0,59 Mbit/s – 0,0 % pertes** |
| mmtc (20 capteurs) | 20 × 20 kbit/s | 0,23 Mbit/s – 40,1 % pertes | **0,40 Mbit/s – 0,0 % pertes** |
| best-effort (hbe) | 20 Mbit/s | 6,28 Mbit/s – 67,3 % pertes | 2,02 Mbit/s – 87,9 % pertes |
| Latence du robot (ping, moyenne) | | 849,1 ms – 29 % pertes ping | 286,2 ms – 0 % pertes ping |

Compteurs des files du goulot `s1-eth1` (tc). Débits ramenés aux 20 s de trafic (le script divisait par ~25 s :
valeurs affichées × 25/20) :

| File | Sans : débit fil / rejetés | Avec : débit fil / rejetés |
|---|---|---|
| q0 embb | ~9,8 Mbit/s / **37 309** (tout le trafic est dans q0) | ~5,8 Mbit/s / **0** |
| q1 urllc | – | ~0,85 Mbit/s / **0** |
| q2 mmtc | – | ~0,76 Mbit/s / **0** |
| q4 best-effort | – | ~2,3 Mbit/s / **31 378** |
| Total | ~9,8 Mbit/s | ~9,7 Mbit/s |

**Conclusion :** sans slicing, tout le trafic partage une seule file : 37 309 paquets rejetés au hasard et toutes
les slices perdent 40 à 52 %. Avec slicing, chaque slice a sa file réservée : **0 perte pour les trois slices 5G**,
tous les rejets sont dans la file du best-effort, qui absorbe seul la congestion. Le goulot est plein (~9,8 Mbit/s)
dans les deux cas : la différence vient uniquement de la répartition.

**Points ouverts :**
- *Débits tc sous-estimés à l'affichage* : division par la durée totale de la mesure au lieu des 20 s de trafic.
  Explique aussi le « goulot à ~8 Mbit/s » de la mesure n°1 (c'était le calcul, pas HTB).
- *Latence du robot avec slicing (286 ms)* plus haute que sans charge (~15 ms). Cause non vérifiée ; piste : le
  1er ping d'un nouveau flux attend l'installation des règles par Ryu, ce qui gonfle la moyenne. À vérifier en
  relevant aussi min et max.
- *Correction (2026-12-04)* : les compteurs tc sont maintenant divisés par les 20 s de trafic ; la mesure enregistre
  chaque ping du robot (moyenne, médiane, min, max, 1er ping). `test_phase7.py` 59/59 ✅.

**Mesure n°3, « avec » seulement (2026-12-04)** : embb 5,46 Mbit/s – 0 % ; urllc 0,60 – 0 % ; mmtc 0,40 – 0 %
(20/20) ; best-effort 2,13 – 87,3 %. Latence du robot : moyenne 83,1 ms, **médiane 77,5 ms**, min 14,8, max 221,0,
1er ping 221 ms, 0 % de pings perdus. Pings (ms) : 221 84 76 68 92 119 19 19 15 56 98 80 159 60.
- La piste « seul le 1er ping est lent (installation des règles par Ryu) » est **réfutée** : le retard dure toute la congestion.
- Par rapport à « sans » (849 ms, 29 % perdus) : latence ÷ 10 et plus aucune perte, mais loin des ~15 ms à vide.
- Deux suspects : la file q1 au goulot, ou la simulation 5G (UERANSIM traite chaque paquet en espace utilisateur dans
  une VM très chargée). Trois pings à 15–19 ms montrent que le chemin réseau peut être rapide : plutôt le 2e suspect.
- Test proposé : pendant la congestion, ping upf2 → ran (classé urllc : même file q1, même chemin, mais sans UERANSIM).

### Partie 2 – 5G, re-vérification des mesures (2026-12-06 et 2026-12-07)
Mêmes scénarios que la mesure n°2, relancés pour vérifier que les résultats se reproduisent (sorties brutes dans
`resultats.txt`).

| Slice | Avec slicing (06/12) | Avec slicing (07/12) | Sans slicing (07/12) |
|---|---|---|---|
| embb (5,5 Mbit/s) | 5,46 Mbit/s, 0 % | 5,46 Mbit/s, 0 % | 2,62 Mbit/s, 50,4 % |
| urllc (0,6 Mbit/s) | 0,60 Mbit/s, 0 % | 0,59 Mbit/s, 0 % | 0,28 Mbit/s, 51,3 % |
| mmtc (20 × 20 kbit/s) | 0,38 Mbit/s, 0 % | 0,38 Mbit/s, 0 % | 0,23 Mbit/s, 37,5 % |
| best-effort (20 Mbit/s) | 2,08 Mbit/s, 87,6 % | 2,00 Mbit/s, 88,0 % | 6,34 Mbit/s, 66,8 % |
| latence robot (médiane) | 69,9 ms | 94,7 ms | 858 ms (14 % de pings perdus) |

- Résultat confirmé : 0 % de pertes pour les 3 slices 5G avec slicing, 37 à 51 % sans.
- Panne s1-s2 (07/12) : 50/50, 49/50, 50/50 pings ; 10,4 → 43,5 → 10,4 ms ; coupure 0,2 s (comme le 04/12).
- La latence du robot sous charge varie d'une mesure à l'autre (70 à 95 ms) : même limite qu'avant, cause non
  localisée.

### Partie 2 – 5G, mesures pendant les tests du tableau de bord (2026-12-14)
Mêmes scénarios, lancés avec le tableau de bord ouvert dans Firefox (sorties brutes dans `resultats.txt`).

| Slice | Avec slicing | Sans slicing |
|---|---|---|
| embb (5,5 Mbit/s) | 5,26 Mbit/s, 0,1 % | 2,43 Mbit/s, 53,9 % |
| urllc (0,6 Mbit/s) | 0,57 Mbit/s, 0 % | 0,28 Mbit/s, 51,9 % |
| mmtc (20 × 20 kbit/s) | 0,39 Mbit/s, 0,2 % (20/20) | 0,22 Mbit/s, 43,6 % (20/20) |
| best-effort (20 Mbit/s) | 1,97 Mbit/s, 88,2 % | 6,40 Mbit/s, 66,7 % |
| latence robot (médiane) | **604 ms** (217 → 1 883 ms) | 857 ms (50 % de pings perdus) |

- Débits et pertes : résultat confirmé une 4e fois (slices 5G protégées avec slicing, ~50 % de pertes sans).
  Files du goulot : aucun rejet sauf best-effort (avec) ; tout dans q0, 37 772 rejets (sans).
- Panne s1-s2 (`panne5g`, 18:17) : 50/50, 50/50, 50/50 pings ; 11,1 → 42,5 → 11,3 ms ; **aucun ping perdu**.
- ⚠ **Anomalie : latence du robot avec slicing ~600 ms**, qui augmente pendant la mesure (alors que 70 à 95 ms
  les 04, 06 et 07/12). Le débit de urllc sur le fil (0,86 Mbit/s) reste sous son minimum (1 Mbit/s) et sa file
  n'a rien rejeté : le retard ne vient sans doute pas de la file q1 du goulot. Hypothèse non vérifiée : la VM
  manque de processeur (Firefox redessine la page chaque seconde pendant que UERANSIM simule 22 terminaux), ce qui
  ralentit le traitement des paquets par UERANSIM. À vérifier : refaire `mesure5g avec` **page fermée** ; si la
  latence revient à ~80 ms, ne pas laisser la page ouverte pendant les mesures de latence.

### Partie 2 – API REST : slice modifiée à chaud (2026-12-14)
Vidéo (embb) 8 → 4 → 8 Mbit/s pendant le trafic, aucune seconde à 0 : pas de coupure. Détail et analyse dans le
journal, phase 9.

### Partie 2 – 5G, mesure n°1 : scénario mal dimensionné (2026-12-04)

Sens descendant, 20 s, goulot 10 Mbit/s, 22/22 terminaux connectés. « sans » = Ryu `SLICING=0`, « avec » = `SLICING=1`.

| Slice | Demandé | Sans slicing | Avec slicing |
|---|---|---|---|
| embb (téléphone) | 6 Mbit/s | 2,64 Mbit/s – 54,0 % pertes | **5,28 Mbit/s – 0,0 % pertes** |
| urllc (robot) | 1 Mbit/s | 0,35 Mbit/s – 63,1 % pertes | **0,74 Mbit/s – 12,2 % pertes** |
| mmtc (20 capteurs) | 20 × 40 kbit/s | 0,32 Mbit/s – 58,3 % pertes | **0,58 Mbit/s – 15,5 % pertes** |
| best-effort (hbe) | 20 Mbit/s | 6,16 Mbit/s – 68,0 % pertes | 1,51 Mbit/s – 90,9 % pertes |
| Latence du robot (ping) | | 816,9 ms – 64 % pertes ping | 5 988,4 ms – 21 % pertes ping |

**Ce qui est démontré :** le slicing protège nettement les slices 5G (pertes embb 54 % → 0 %, urllc 63 % → 12 %,
mmtc 58 % → 15,5 %) et c'est le best-effort qui absorbe la congestion (68 % → 91 % de pertes), comme en partie 1.

**Pourquoi il reste des pertes avec le slicing (analyse des rapports bruts iperf3 de la mesure « avec ») :**

1. *Surcoût du tunnel GTP-U (calculé).* Les files garantissent un débit **sur le fil**, en-têtes compris. Chaque
   paquet 5G porte ~86 octets en plus (IP/UDP intérieur, GTP-U + extension, IP/UDP extérieur, Ethernet). C'est peu pour
   la vidéo (paquets de 1 348 o) mais énorme pour les petits paquets :

   | Slice | Taille utile | Taille sur le fil | Demandé (utile) | Demandé sur le fil | Minimum garanti |
   |---|---|---|---|---|---|
   | embb | 1 348 o | ~1 434 o (× 1,06) | 6 Mbit/s | ~6,4 Mbit/s | 6 |
   | urllc | 200 o | ~286 o (× 1,43) | 1 Mbit/s | ~1,4 Mbit/s | 1 |
   | mmtc | 100 o | ~186 o (× 1,86) | 0,8 Mbit/s | ~1,5 Mbit/s | 1 |

   → chaque slice 5G demande **plus que sa garantie** ; l'excédent doit être emprunté, et il n'y a que 0,5 Mbit/s
   libre (10 − 9,5), partagé aussi avec le best-effort. Erreur de dimensionnement du scénario, pas du slicing.
2. *Latence du robot (conséquence de 1).* La file q1 reçoit ~1,4 Mbit/s pour ~1 Mbit/s de service : elle se remplit
   et chaque paquet (y compris les pings) attend plusieurs secondes avant de sortir (« bufferbloat »). Sans slicing,
   la file unique se vide à 10 Mbit/s : attente plus courte (817 ms) mais 64 % des pings perdus. Le slicing isole bien :
   la surcharge du robot reste dans sa file et ne gêne pas la vidéo.
3. *Débit total inférieur à 10 Mbit/s (non expliqué, à vérifier).* Pendant la congestion, la somme reçue sur le fil
   est ~8,3 Mbit/s (embb ~5,1, urllc ~0,9, mmtc ~1,0, best-effort ~1,3). La vidéo reçoit moins que ses 6 Mbit/s mais
   ne perd presque rien (1 paquet sur 11 127) : ses paquets sont retardés, puis la file se vide à 7–9 Mbit/s
   quand le best-effort s'arrête (3 dernières secondes). Hypothèses : imprécision de HTB avec beaucoup de petits
   paquets dans une VM, ou limite de traitement de UERANSIM dans ran. À vérifier avec `tc -s class show dev s1-eth1`.

**Correction (2026-12-04) :** scénario redimensionné pour que chaque slice 5G tienne dans son minimum
**sur le fil** : embb 5,5 Mbit/s (paquets 1 300 o → ~5,9 sur le fil ≤ 6), urllc 0,6 Mbit/s (200 o → ~0,9 ≤ 1),
capteurs 20 × 20 kbit/s (100 o → ~0,7 ≤ 1). La mesure relève aussi les compteurs `tc` de chaque file du goulot
(débit sur le fil, paquets rejetés) pour vérifier le point 3. Tests : `test_phase7.py` 53/53 ✅.
→ Mesure n°2 faite : 0 % de pertes pour les trois slices 5G avec slicing (voir plus haut).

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

### Phase 7 – 5G dans Mininet (2026-12-04)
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
- Mesures `sans` / `avec` faites (22/22 terminaux) : voir Résultats, partie 2, mesure n°1.

### Phase 8 – Bonus : panne et refus d'admission (2026-12-04)
**Panne d'un lien (reroutage automatique)**
- `slice_config.py` : `candidate_paths` (chemin de la slice puis les autres chemins du losange), `choose_path`
  (premier chemin sans lien en panne), `port_links` (quel lien derrière chaque port).
- `slicing.py` : écoute les messages « état de port » des switches ; quand un lien entre switches tombe ou revient,
  efface les règles des flux (marquées par un cookie, la règle par défaut reste) dans tous les switches ; les paquets
  suivants reviennent à Ryu, qui recalcule les chemins en évitant le lien en panne. Le journal affiche
  « Lien s1-s2 EN PANNE », puis les flux reroutés « chemin s4-s3-s1 (SECOURS, panne) », puis « RETABLI ».
- `topo.py panne5g` : ping du robot toutes les 0,2 s pendant 30 s avec le best-effort en fond ; lien s1-s2 coupé de
  t = 10 s à t = 20 s. Résultat : envoyés / reçus / latence médiane avant, pendant, après, et plus longue coupure.
- Vérifié sans Mininet : simulation dans le conteneur Ryu avec de faux switches : urllc par s1-s2-s4 → panne →
  effacement dans les 4 switches → urllc par s1-s3-s4 → retour → s1-s2-s4 ✅.
- **Test réel dans Mininet (2026-12-04, Ryu SLICING=1, best-effort 20 Mbit/s en fond)** ✅ :

  | Phase | Envoyés | Reçus | Latence médiane |
  |---|---|---|---|
  | avant (chemin rapide s2) | 50 | 50 | 11,1 ms |
  | pendant la panne (secours s3) | 50 | 49 | 42,5 ms |
  | après retour du lien | 50 | 50 | 12,4 ms |

  Plus longue coupure : **0,2 s** (1 ping perdu sur 150). Ryu reroute le robot par s3 dès la panne (latence
  ~11 → ~43 ms, cohérent avec 2 ms/lien contre 10 ms/lien) puis le remet sur s2 au retour du lien. Sans cette
  détection, le robot aurait été coupé pendant les 10 s de la panne.

**Refus d'admission**
- `slices_refus.json` = `slices.json` + une slice « video4k » (min 2 Mbit/s) : somme des minimums 11,5 > 10.
- `python3 qos_from_slices.py slices_refus.json --dry-run` → « Refus d'admission … somme des minimums (11.5) >
  capacité (10) », aucune file créée (code 1).
- Ryu avec `-e SLICES_FILE=/app/slices_refus.json` → « Configuration REFUSEE … », contrôleur arrêté (vérifié dans
  le conteneur) ✅.
- Tests : `test_phase8.py` 24/24 ✅ (et 137 tests des phases précédentes toujours OK).

### Phase 9 – Bonus : API REST pour gérer les slices à chaud (2026-12-14)
**But** : montrer le côté programmable du SDN. Jusqu'ici les slices étaient fixées au démarrage par
`slices.json` ; avec l'API, on les change pendant que le trafic passe (ex. vidéo 6 → 4 Mbit/s sans coupure).

**Requêtes** (port 8080 de la VM ; Ryu est lancé avec `--network host`)

| Requête | Effet |
|---|---|
| `GET /slices` | liste des slices, capacité, somme des minimums |
| `GET /slices/embb` | une slice |
| `PUT /slices/embb` + `{"min_mbps": 4, "max_mbps": 4}` | change débit min / max, chemin (`path`) ou `description` |
| `DELETE /slices/mmtc` | supprime la slice : son trafic passe en best-effort, ses UE restent joignables |

Exemple : `curl -X PUT -d '{"min_mbps": 4}' localhost:8080/slices/embb`
- Chaque demande repasse **le contrôle d'admission** : `embb` à 9 Mbit/s → refus « somme des minimums (12.5) >
  capacité (10) » (HTTP 400), rien ne change. Interdit : supprimer best-effort, changer le numéro de file.
- Débit modifié → la **file HTB existante** est modifiée (pas recréée) : le flux ne doit pas être coupé.
- Chemin modifié → les règles des flux sont effacées ; elles sont réinstallées au paquet suivant (nouveau chemin).
- Les changements restent en mémoire (le fichier `slices.json` n'est pas modifié).

**OVSDB : pourquoi l'API en a besoin**

OVSDB (Open vSwitch Database) est à la fois la **base de configuration** d'Open vSwitch (programme `ovsdb-server`,
qui tourne avec OVS) et le **protocole** normalisé pour la lire et la modifier (RFC 7047, messages JSON sur TCP).
Ce n'est pas une bibliothèque. Comme OpenFlow, c'est un protocole entre un contrôleur et un switch, mais pour
autre chose :

```
                 Ryu (contrôleur)
                  │            │
     OpenFlow     │            │   OVSDB
   (port 6653)    │            │  (port 6640)
  « que faire de  │            │  « comment est construit
   chaque paquet »│            │   le switch »
                  ▼            ▼
   ┌──────────────────────────────────────────┐
   │  Open vSwitch                            │
   │  table des flux      base de configuration│
   │  (règles)            (ports, QoS, files, │
   │                       débits min / max)  │
   └──────────────────────────────────────────┘
```

| | OpenFlow | OVSDB |
|---|---|---|
| Rôle | ce que devient **chaque paquet** | **comment le switch est construit** |
| Exemple | « ce flux sort par le port 4, dans la file q0 » | « la file q0 a un minimum de 6 Mbit/s, un maximum de 10 » |
| Analogie | l'agent qui indique la voie à chaque voiture | le service qui fixe la largeur des voies |
| Dans le projet | Ryu depuis le début | `ovs-vsctl` (dans `qos_from_slices.py`), et maintenant l'API |

- OpenFlow peut seulement dire « mets ce paquet dans la file q0 » ; il ne sait pas changer le débit d'une file.
  Ce débit est rangé dans OVSDB : pour « vidéo 6 → 4 », il faut écrire dans OVSDB.
- `ovs-vsctl` n'est qu'un client OVSDB en ligne de commande. Ryu tourne dans Docker, sans `ovs-vsctl`, et la
  bibliothèque OVSDB de Ryu ne connaît pas les colonnes QoS : `ovsdb_queues.py` parle donc directement le protocole
  (environ 100 lignes, bibliothèque standard).
- `topo.py` ouvre la base en TCP **seulement en local** (`ovs-vsctl set-manager ptcp:6640:127.0.0.1`) et la
  referme à la fin (`del-manager`).

Trajet d'une requête :
```
curl PUT embb min 4
   → Ryu (API) : contrôle d'admission OK ?
   → OVSDB : « file q0 : min-rate = 4000000 »
   → Open vSwitch change la classe HTB du goulot (s1-eth1)
   → le flux vidéo reste dans la même file, avec le nouveau débit : pas de coupure
```

**Fichiers**
- `ovsdb_queues.py` (nouveau) : client OVSDB (lire les files d'un port, modifier min-rate / max-rate d'une file).
- `slice_config.py` : `update_slice`, `delete_slice` (sur une copie, validée en entier : si refus, rien ne change),
  `ue_routes` (plages d'UE retenues au démarrage : une slice supprimée ne rend pas ses UE injoignables).
- `slicing.py` : routes REST (`SliceApi`), `api_update`, `api_delete`, journal « API : slice embb modifiee … ».
- `topo.py` : ouvre / ferme OVSDB en local.
- `test_api.py` : 39 tests (logique + client OVSDB face à un faux serveur) ; 200 tests au total ✅.

**Vérifié sans Mininet** : Ryu dans Docker branché sur une base OVSDB de test (`ovsdb-server` lancé sans sudo,
5 files créées comme `qos_from_slices.py`) : GET, PUT 6 → 4 (file q0 bien à 4 Mbit/s dans la base), refus
d'admission, champ interdit, JSON invalide, chemin inconnu, slice inconnue (404), DELETE mmtc, refus de supprimer
best-effort ✅.

**Test réel dans Mininet (2026-12-14, Ryu SLICING=1, sans la 5G)** ✅
- Flux « vidéo » UDP 8 Mbit/s upf1 → ran (reconnu embb par l'IP de upf1, file q0), mesuré côté ran chaque seconde
  (`ran iperf3 -c 10.0.0.11 -u -b 8M -t 45 -i 1 -R`) ; best-effort UDP 20 Mbit/s hbe → ran en fond.
- t ≈ 5 s : `curl -X PUT -d '{"min_mbps": 4, "max_mbps": 4}' localhost:8080/slices/embb` ;
  t ≈ 23 s : `curl -X PUT -d '{"min_mbps": 6, "max_mbps": 10}' localhost:8080/slices/embb`.

  | Temps | Débit reçu | Pertes | Explication |
  |---|---|---|---|
  | 0-5 s | 8,0 Mbit/s | 0 % | normal (min 6, max 10) |
  | 5-6 s | 4,8 | 0 % | max → 4 : effet dans la seconde |
  | 6-11 s | 3,9 | 0 % | le surplus attend dans la file q0 |
  | 11-23 s | 3,9 | 51 % | file pleine : le surplus (8 − 4) est jeté |
  | 23-29 s | 9,7 | 0 % | max → 10 : la file accumulée se vide (rattrapage) |
  | 30-45 s | 8,0 | 0 % | retour à la normale |

- **Aucune seconde à 0, iperf3 jamais interrompu : changement à chaud sans coupure** ✅. Total : 6,64 Mbit/s reçus en
  moyenne, 17 % de pertes (toutes pendant le plafond, attendu : 8 Mbit/s envoyés dans 4).
- Best-effort : 2,14 Mbit/s en moyenne sur 70 s (≈ 1,8 normalement, jusqu'à son max de 3 pendant le plafond d'embb,
  presque rien pendant les ~6 s de rattrapage d'embb).
- OVS : la file q0 repasse bien à `min-rate=6000000, max-rate=10000000` (`sudo ovs-vsctl list queue`).
- Refus à chaud : `{"min_mbps": 9, "max_mbps": 10}` → « REFUSEE : somme des minimums (12.5) > capacité (10) ».
- Journal Ryu : `API : slice embb modifiee : min 6 -> 4, max 10 -> 4 Mbit/s … (somme des minimums 7.5 / 10)`.

**Analyse**
- Le **minimum** est une garantie, pas une limite : avec min 6 / max 10, embb peut monter à 10 si les autres
  n'utilisent pas leur part. Pour un effet visible en démo, changer aussi le **maximum** (plafond).
- **File trop longue** : pendant le plafond, environ 2 000 paquets (≈ 355 paquets/s en trop pendant ~6 s) ont été
  mis en attente avant la première perte. Estimation (non mesurée) : plusieurs secondes de retard ajouté. Pour une
  vraie vidéo ce retard serait gênant ; réduire la longueur de la file serait une amélioration.

### Phase 10 – Bonus : tableau de bord en direct (2026-12-14)
**But** : rendre la démo visible. Au lieu de lire des lignes iperf3, on voit en direct comment les slices se
partagent le goulot, et on pilote les slices depuis la même page.

**Ouvrir** : Ryu + `sudo python3 topo.py` lancés, puis dans Firefox **http://127.0.0.1:8080/**

**Ce que montre la page**
- Une **courbe par slice** (débit sur le goulot s1-eth1, 2 dernières minutes, rafraîchie chaque seconde), avec la
  ligne du goulot à 10 Mbit/s ; au survol, la valeur de chaque slice à cet instant.
- Une **2e courbe : paquets rejetés par seconde** dans chaque file (file pleine). C'est l'image du résultat
  principal : avec slicing, seul le best-effort a des rejets ; sans slicing, tout le trafic en a.
- Le **tableau des slices** : file, chemin prévu, **chemin actuel** (ex. `⚠ s1-s2-s4 (SECOURS)` en rouge pendant
  une panne), min, max, débit actuel, paquets rejetés par seconde, boutons
  « Appliquer » (PUT de l'API) et « Supprimer » (DELETE) ; la somme des minimums (contrôle d'admission).
- L'**état des 4 liens** entre switches (✔ OK / ✖ EN PANNE) : le test de panne de la phase 8 devient visible.
- Le **journal du contrôleur** : changements par l'API, refus d'admission, pannes et retours de lien.
- Un bandeau si le slicing est désactivé (SLICING=0 : tout le trafic dans q0) ou si Ryu ne répond plus.

**Comment ça marche (à expliquer)**
```
            chaque seconde                         chaque seconde
 page web  ── GET /stats ──►  Ryu  ── OpenFlow « queue stats » ──►  s1
 (Firefox) ◄── JSON ────────       ◄── compteurs de chaque file ───  (port goulot s1-eth1)
     │                              │
     └── boutons : PUT / DELETE ──► API REST (phase 9) ── OVSDB ──► files HTB
```
0. **Chemin actuel** : quand Ryu installe les règles d'un nouveau flux, il note le chemin choisi pour sa slice
   (normal ou secours). Après une panne ou un retour de lien, il l'oublie ; il est recalculé au paquet suivant.
1. **Mesurer** : chaque file du switch a des compteurs qui ne font qu'augmenter (octets envoyés `tx_bytes`,
   paquets rejetés `tx_errors`). Ryu les demande à s1 chaque seconde avec le message OpenFlow standard
   « queue stats ». Une file = une slice, donc on a directement le débit de chaque slice :
   `débit = (octets maintenant − octets il y a 1 s) × 8 / 1 s` (`queue_stats.py`).
2. **Garder** : Ryu garde les 120 derniers points (2 minutes) et les 30 derniers événements.
3. **Afficher** : la page (`dashboard.html`, HTML + JavaScript, sans bibliothèque ni Internet) lit `GET /stats`
   chaque seconde et redessine la courbe (SVG).
4. **Agir** : les boutons appellent l'API de la phase 9 ; le résultat (accepté ou refusé) s'affiche en dessous et
   dans le journal.

C'est le principe du SDN : le contrôleur a une **vue globale** du réseau (il interroge les switches) et peut
**agir** dessus ; le tableau de bord rend les deux visibles au même endroit.

**Choix : page faite maison plutôt que Prometheus + Grafana.** Grafana sert à regarder, pas à agir (pas de boutons
vers l'API) ; il faudrait 2 conteneurs de plus et un « exporteur » pour donner les chiffres de Ryu à Prometheus.
Ici, Ryu sert lui-même la page : rien à installer, moins de risques le jour de la démo. Prometheus / Grafana
restent une piste pour un vrai réseau (historique long, alertes).

**Les débits sont mesurés « sur le fil »** (en-têtes compris, comme les garanties HTB) : un peu plus que ce
qu'affiche iperf3 (ex. 8 Mbit/s iperf3 ≈ 8,2 Mbit/s sur le fil ; plus pour les petits paquets GTP-U).

**Fichiers**
- `queue_stats.py` (nouveau) : compteurs cumulés → débits (Mbit/s) et rejets (paquets/s).
- `slicing.py` : demande des stats chaque seconde (`poll_stats`), réception (`on_queue_stats`), journal
  (`event`), routes `GET /` (la page) et `GET /stats`.
- `dashboard.html` (nouveau) : la page.
- `test_dashboard.py` : 27 tests ; 227 tests au total ✅.

**Vérifié sans Mininet** : vrai Ryu dans Docker + **faux switch s1** (petit programme qui parle OpenFlow 1.3 :
renvoie des compteurs de files, envoie les paquets d'un flux vidéo et d'un flux robot, simule une panne) + base
OVSDB de test ; page capturée avec Firefox. Scénario embb 8 → 4 → 8, refus d'admission, panne simulée de s1-s3
(embb affiché `⚠ s1-s2-s4 (SECOURS)`, lien en rouge, PANNE puis RETOUR dans le journal), mode SLICING=0 (bandeau,
« tout le trafic », boutons désactivés) ✅.
- Bug trouvé pendant ce test : Ryu utilise déjà en interne un attribut `events` (sa file de messages) ; le journal
  s'appelait aussi `events` et bloquait le contrôleur. Renommé `journal` (+ un test pour l'éviter).

**Panne et tableau de bord** : la courbe montre le débit dans la file du goulot, quel que soit le chemin dans le
losange ; c'est la colonne « Chemin actuel » qui montre le reroutage. Sans la 5G, couper **s1-s3** (chemin de
embb et du best-effort) : la vidéo passe en SECOURS par s2 et sa courbe continue. Couper s1-s2 ne touche que
urllc et control, sans trafic hors 5G (à voir avec `topo.py panne5g`).

**Test réel dans Mininet (2026-12-14)** ✅ : `topo.py 5g` (5G active, Ryu SLICING=1), robot simulé par
`srv ping -i 0.2 10.46.0.2`, puis `link s1 s2 down` / `up` à la main en regardant la page : reroutage du robot
visible sur le tableau de bord (capture d'écran faite pendant la panne). Les valeurs chiffrées de ce test (pings,
latence) n'ont pas été relevées ; celles du test automatique `panne5g` sont dans la phase 8.

**Comment montrer le reroutage en démo** (mode manuel, plus parlant que `panne5g` qui dure 10 s) :
```
sudo python3 topo.py 5g                      # Ryu SLICING=1, page http://127.0.0.1:8080/ ouverte
mininet> srv ping -i 0.2 10.46.0.2 > /tmp/robot.txt &
mininet> link s1 s2 down                     # page : s1-s2 EN PANNE, urllc et control « ⚠ s1-s3-s4 (SECOURS) »
mininet> link s1 s2 up                       # page : retour s1-s2-s4, RETOUR dans le journal
```
En parallèle : `tail -f /tmp/robot.txt` (latence ~11 → ~43 ms) et
`tail -f ~/sdn/ryu.log | grep --line-buffered -E "PANNE|RETABLI|SECOURS|10.46"`.

Étapes du reroutage (à expliquer) : 1) s1 et s2 envoient un message OpenFlow PortStatus (port tombé) ;
2) Ryu note le lien en panne et efface les règles des flux (cookie) dans les 4 switches ; 3) le paquet suivant du
robot remonte au contrôleur (packet-in) ; 4) Ryu prend le premier chemin de la slice qui évite le lien en panne
(s2 puis s3 → s3) et installe les règles ; 5) au retour du lien, même chose dans l'autre sens.

**Reste possible** : captures du tableau de bord pendant `mesure5g avec` et `mesure5g sans` pour la démo.

### Phase 11 – Bonus ML, étape 1 : générateur de trafic à profil variable (2026-12-19, branche `ml`)
But de la partie ML : un agent qui prévoit la demande de chaque slice et ajuste les minimums par l'API REST
**avant** la congestion. Comparaison prévue sur le même trafic : statique / règle réactive / ML.
- `ml/trafic.py` : « journée » accélérée de 180 s tirée d'une graine (même graine = même trafic). Vidéo embb
  calme (1,5–2,5 Mbit/s) → montée → pointe (7–8,5 Mbit/s, soit ~7,5–9 sur le fil, au-dessus du minimum 6)
  → descente → calme. Émetteur UDP (srv) et récepteur (ran) maison : chaque paquet porte son numéro, sa seconde
  d'émission et son heure d'envoi, d'où **pertes et délai pour chaque seconde** (iperf3 ne donne qu'un total).
- `ml/journee.py` + mode `sudo python3 topo.py ml5g <etiquette> [nb_journees] [graine]` : embb (profil),
  urllc 0,6 Mbit/s (outil maison), mmtc 20×20 kbit/s et best-effort 20 Mbit/s (iperf3, comme la mesure 5G).
  Résultats dans `ml/runs/<etiquette>/j<graine>/journee.csv` (une ligne par seconde) + résumé par phase.
- Tests : `python3 -B ml/test_ml_trafic.py` (21, dont un vrai envoi/réception sur 127.0.0.1). Anciens tests inchangés.
- Essai réel (graine 1, slicing statique, Ryu SLICING=1) — pertes % / délai médian ms par phase :

  | Slice | calme | montée | pointe | descente |
  |---|---|---|---|---|
  | embb | 0,0 / 53 | 0,0 / 67 | **18,3 / 1606** | 6,6 / 1096 |
  | urllc | 0,0 / 40 | 0,0 / 48 | 0,0 / 52 | 0,0 / 43 |

  Comme prévu : à la pointe la vidéo veut ~8,5 Mbit/s sur le fil mais n'a que 6 garantis + une part du reste
  (hbe prend jusqu'à 3) → 18 % de pertes et 1,6 s d'attente dans la file pleine (encore 6,6 % pendant la
  descente, le temps que la file se vide). Le robot n'est pas touché. C'est le cas que l'agent ML doit corriger.

### Phase 11 – Bonus ML, étape 2 : collecte des données (2026-12-19)
- `ml/collecte.py` : pendant chaque journée, un fil lit GET /stats chaque seconde → `stats.csv` (débit sur le
  fil et rejets des 5 files). Le modèle n'apprend que sur ce que l'agent pourra voir en direct.
- Exemples d'apprentissage : entrée = 10 dernières secondes de la **demande estimée** de la vidéo (débit passé
  + paquets rejetés × 1386 o, car le débit seul plafonne pendant la congestion) ; cible = vraie demande sur le
  fil 5 s plus tard (connue par le profil). `python3 -B ml/collecte.py ml/runs/collecte` → `ml/donnees/`.
- Tests : `python3 -B ml/test_ml_collecte.py` (18, dont le collecteur face à un faux /stats).

- Collecte réelle : 12 journées (graines 1 à 12, slicing statique) → 1 992 exemples (`ml/donnees/exemples_collecte.csv`).
  Vérification journée 1 : à la pointe, demande estimée ≈ 8,9 Mbit/s = vraie demande (la file q0 ne passe que
  ~7,2, le reste est rejeté) ; retard de quelques secondes au début de la montée et à la descente (la file se
  remplit puis se vide).

### Phase 11 – Bonus ML, étape 3 : modèle de prévision (2026-12-19)
- `ml/modele.py` (entrées communes entraînement/agent : 10 s d'historique + pentes 2 s et 5 s, moyenne, écart)
  et `ml/entrainer.py` (scikit-learn 1.10 dans `~/sdn/.venv`, non commité : `.venv/bin/python -B ml/entrainer.py`).
- 4 méthodes comparées en **validation croisée par journée** (on teste toujours sur une journée jamais vue) —
  erreur moyenne de la prévision à 5 s, Mbit/s :

  | Méthode | total | calme | montée | pointe | descente | sous-estimation montée |
  |---|---|---|---|---|---|---|
  | naïve (rien ne change) | 1,07 | 0,40 | 2,14 | 0,69 | 2,56 | 2,14 |
  | tendance (droite) | 1,02 | 0,57 | 1,64 | 0,63 | 2,33 | 1,62 |
  | régression linéaire | 1,07 | 0,74 | 1,37 | 1,06 | 1,78 | 1,30 |
  | **Random Forest** | **0,68** | **0,40** | **1,18** | **0,55** | **1,16** | **0,95** |

  La forêt est la meilleure dans toutes les phases : −36 % d'erreur au total, −45 % pendant la montée, −55 %
  pendant la descente par rapport à la méthode naïve. Elle bat aussi la droite et la régression linéaire, donc
  le ML apporte plus qu'une règle simple. Entrées les plus utiles : valeur actuelle (68 %), pente 5 s (14 %).
- Figures `ml/figures/` : prévision vs réel sur la journée 12, erreur par phase, importance des entrées.
  Sur la journée 12, la forêt voit la montée ~5 s avant la méthode naïve ; défauts : quelques creux pendant la
  pointe (jusqu'à 6,3) et des petits pics au calme → l'agent devra lisser et garder une marge.
- Modèle final (12 journées) : `ml/modele_foret.pkl` (non commité, 7 Mo : recréé par `ml/entrainer.py` en ~1 min). Tests : `.venv/bin/python -B ml/test_ml_modele.py` (13).

### Phase 11 – Bonus ML, étape 4 : l'agent (boucle fermée) (2026-12-19)
- `ml/agent.py` (`.venv/bin/python -B ml/agent.py --mode statique|reactif|ml`, sans sudo) : chaque seconde il lit
  /stats, calcule le besoin de la vidéo et envoie les minimums par PUT /slices.
  - **réactif** = règle simple : besoin = demande mesurée maintenant. **ml** = besoin = prévision à 5 s de la forêt
    (plus haute des 3 dernières, jamais sous la demande mesurée). Les deux modes ne diffèrent que par la prévision.
  - Plan : la vidéo prend d'abord la marge libre (0,5), puis le best-effort (min 1 → 0,2, plafond 3 → 0,5), puis
    les capteurs (1 → 0,8) ; minimum vidéo de 6 à 7,5. Le robot et la signalisation ne sont jamais touchés.
  - Ordre des appels : on libère avant de monter la vidéo, on baisse la vidéo avant de rendre → l'admission ne
    refuse jamais (somme ≤ 10 à chaque instant). Hystérésis : écart ≥ 0,2, baisse au plus toutes les 3 s.
  - État en direct `GET http://127.0.0.1:8081/ml/state` (CORS pour le tableau de bord), `POST /ml/mode`.
    Journal seconde par seconde `ml/journaux/agent_<date>.csv`. Ctrl+C remet slices.json.
- Limite physique mesurée (12 journées) : à la pointe, vidéo 7,2 + best-effort 1,2 + autres 1,6 = 10 Mbit/s.
  En coupant le best-effort, la vidéo peut monter à ~8,2 au mieux : les pointes plus hautes gardent des pertes.
- `ml/comparer.py` : tableau statique / réactif / ml sur la même journée (graine 100, jamais vue : pointe 8,2 sur
  le fil) + figure `ml/figures/essais.png`. Tests : `.venv/bin/python -B ml/test_ml_agent.py` (32, dont un faux
  Ryu avec le vrai contrôle d'admission).

### Phase 11 – Bonus ML, étape 4 : premiers essais réels (2026-12-19, journée 100 jamais vue)
Ryu **relancé avant chaque essai** (sinon il garde les liens « en panne » de la topologie précédente → ran
injoignable, vu sur un premier essai réactif raté). `.venv/bin/python -B ml/comparer.py 100` :

| Mode | pertes vidéo pointe | total | délai vidéo pointe | délai vidéo transition* | robot | best-effort calme/pointe |
|---|---|---|---|---|---|---|
| statique | 10,7 % | 5,6 % | 1 611 ms | 899 ms | 0 % | 3,0 / 1,19 Mbit/s |
| réactif | 0,0 % | 0,0 % | 411 ms | 296 ms | 0 % | 3,0 / 0,23 Mbit/s |
| ML | 0,2 % | 0,1 % | 439 ms | **165 ms** | 0,1 % | 3,0 / 0,23 Mbit/s |

\* transition = 10 dernières s de montée + 10 premières s de pointe (médiane).
- La boucle automatique (réactif ou ML) supprime les pertes de la pointe (10,7 % → ~0) en prenant la part du
  best-effort (1,19 → 0,23 Mbit/s), puis la lui rend au calme (3,0).
- **Apport propre du ML = l'anticipation** : l'agent ML monte la vidéo quand la demande mesurée n'est qu'à
  2,8 Mbit/s (prévision 6,4), le réactif attend 7,2. Pendant la transition, le délai de la vidéo est
  presque divisé par 2 (165 ms contre 296 ms, max 277 contre 324). Sur les pertes, pas de différence : cette
  pointe (8,2 sur le fil) tient dans ce que l'agent peut libérer, le réactif suffit.
- Pics de délai pendant l'essai ML (s 86–102 et s 142, au calme) **en même temps sur la vidéo et le robot**,
  qui n'ont ni la même file ni le même chemin, sans aucune décision de l'agent à ces instants → hoquet de la
  VM / UERANSIM (cf. anomalie de latence du robot), pas le slicing. Ils causent les 0,2 % / 0,1 % de pertes.
- Biais à corriger : dans l'essai réactif, la 1re hausse (6,69) a été refusée par l'admission à cause d'un
  arrondi (somme 10,000000000000002, bug corrigé dans 47acbca) → le réactif a perdu ~3 s. À refaire.

### Phase 11 – Bonus ML, étape 4 : essais refaits (2026-12-19 soir, journée 100, mêmes conditions)
Les 3 essais refaits à la suite (23 h 02 – 23 h 23), Ryu et agent relancés avant chaque essai, bug d'arrondi
corrigé (aucun refus d'admission dans le journal de l'agent). `.venv/bin/python -B ml/comparer.py 100` :

| Mode | pertes vidéo pointe | descente | total | délai vidéo pointe | délai vidéo transition | robot | best-effort calme/pointe |
|---|---|---|---|---|---|---|---|
| statique | 10,9 % | 3,7 % | 5,7 % | 1 568 ms | 844 ms | 0 % | 3,0 / 1,2 Mbit/s |
| réactif | 0,0 % | 0,0 % | 0,0 % | 191 ms | 57 ms | 0 % | 3,0 / 0,22 Mbit/s |
| **ML** | **0,0 %** | **0,0 %** | **0,0 %** | **60 ms** | **45 ms** | 0 % | 3,0 / 0,23 Mbit/s |

- VM moins chargée que pour les premiers essais (délai au calme 28 ms au lieu de ~50) : pas de hoquets, ces
  chiffres remplacent ceux des premiers essais.
- La boucle automatique supprime les pertes (10,9 % → 0) en prenant la part du best-effort à la pointe.
- **Apport du ML = l'anticipation** : à la pointe, délai de la vidéo divisé par 3 par rapport au réactif
  (60 contre 191 ms), car la vidéo est montée avant que la file q0 se remplisse. Le robot n'est jamais touché.
- Vérification dans les journaux de l'agent (`ml/journaux/agent_20261219_225747.csv` réactif,
  `agent_20261219_230848.csv` ML) : le ML monte la vidéo quand la demande mesurée n'est qu'à 2,6 Mbit/s
  (prévision 6,0) et atteint le maximum (7,49) en 2 s, contre 5 s pour le réactif. Minimum vidéo moyen
  identique (6,34 ML contre 6,37 réactif) : le gain vient de l'anticipation, pas d'une réservation en plus.

### Phase 11 – Bilan objectif du ML et suite (2026-12-19)
**Solide** : même journée pour les 3 modes (graine 100, jamais vue à l'entraînement), essais dans les mêmes
conditions ; modèle validé par journée (bat naïve, tendance et régression linéaire) ; boucle fermée complète
(/stats → prévision → PUT /slices), aucun refus d'admission, robot jamais touché.

**Fragile (à dire dans le rapport)** :
1. Un seul essai par mode : les délais dépendent de la charge de la VM (calme ~50 ms aux premiers essais,
   28 ms ce soir) → « 60 contre 191 ms » est encourageant, pas encore une preuve.
2. Sur les pertes, ML = réactif (0 % tous les deux) : son seul apport mesuré est le délai en transition.
   Cause : le réactif réagit en 1 s, presque instantanément, donc il rattrape vite.
3. Coût voulu : le best-effort tombe à 0,22 Mbit/s à la pointe.
4. Pointe plus haute non testée : au-delà de ~8,2 Mbit/s sur le fil, pertes dans tous les modes (capacité).

En résumé : la prédiction est complète techniquement, mais son **utilité** n'est pas encore bien démontrée.

**Autres usages possibles du ML** (non faits) : classification du trafic par son comportement (sans l'IP de
l'UPF), détection d'anomalies (capteur qui envoie 100× trop), apprentissage par renforcement (trop d'essais
nécessaires avant le 26), choix du chemin (peu utile avec 2 chemins). Choix : renforcer la prédiction d'abord ;
la détection d'anomalies serait le meilleur ajout s'il reste du temps.

**Suite prévue** :
- **A (prioritaire)** : délai de réaction réglable dans l'agent (0, 3, 5, 10 s avant qu'une décision
  s'applique, comme dans un vrai réseau où changer une slice prend des secondes) et comparaison réactif / ML
  pour chaque délai → montrer le cas où le ML évite des pertes que le réactif ne peut pas éviter.
- B : refaire statique / réactif / ML sur les graines 101 et 102 (résultat qui se répète).
- C ✅ : courbe « demande réelle / prévision ML » en direct dans le tableau de bord (voir plus bas).
- D : partie ML du rapport (but, modèle, essais, limites).

### Phase 11 C – Carte « Agent ML » dans le tableau de bord (2026-12-20)
Nouvelle carte sous les deux graphes (`dashboard.html`), qui lit `GET http://127.0.0.1:8081/ml/state` chaque seconde :
- **demande réelle** de la vidéo (débit q0 + rejets, trait plein) ;
- **prévision ML** en pointillés, tracée **à l'instant qu'elle vise** (t + 5 s) : la courbe déborde dans une
  zone grisée « +5 s » à droite, on voit le modèle annoncer la pointe avant qu'elle arrive ;
- **minimum garanti à embb** (en escalier) : ce que l'agent a vraiment demandé à Ryu ;
- boutons **statique / reactif / ml** (`POST /ml/mode`), erreur moyenne de prévision sur 30 s, 6 dernières décisions.
Si l'agent n'est pas lancé, la carte l'indique et le reste du tableau de bord marche comme avant.
Vérifié sans Mininet (faux Ryu + faux agent, capture Firefox) ; **reste à voir dans Mininet avec le vrai agent.**
`test_dashboard.py` : 6 tests de plus (33).

### Phase 12 – Précision du modèle, étape 1 : mesurer la demande avant le goulot (2026-12-20)
**Constat** (12 journées de collecte) : la demande vue par Ryu (débit sorti de la file q0 + rejets) s'écarte du
vrai débit envoyé de 0,13 à 0,33 Mbit/s au calme, et bien plus pendant la montée. Cause : Ryu ne voit que ce qui
**sort** de la file ; les paquets qui **attendent** dedans sont invisibles. Le modèle apprenait donc sur une
mesure fausse. Une erreur de 0 reste impossible (début de montée et bruit tirés au hasard), mais cette part-là
peut disparaître.

**Changement** : chaque seconde, Ryu demande aussi à s4 ses compteurs de ports (OpenFlow « port stats ») et
calcule les octets **reçus depuis l'hôte de chaque slice** (upf1 pour embb, port 4) : c'est la demande avant le
goulot. Elle est ajoutée à chaque point de `GET /stats` (`"demand": {file: Mbit/s}`, seulement si la mesure de s4
a moins de 2 s).
- `slice_config.entry_ports()` : file → (switch, port) d'après l'IP de chaque slice (embb, urllc, mmtc, control).
- `ml/collecte.py` (colonnes `entree_q0..q4` dans `stats.csv`) et `ml/agent.py` utilisent cette mesure si elle
  existe, sinon l'ancienne (anciennes journées toujours lisibles). Légende du tableau de bord mise à jour.
- Petit défaut connu : les octets reçus de upf1 comprennent aussi le peu de trafic montant de upf1 vers srv.
- Tests : +3 dans test_dashboard.py (36), +5 collecte (23), +2 agent (35). Ryu démarre sans erreur.
- Essai réel (journée 1, `ml/runs/test_entree`, slicing statique sans agent, Firefox fermé) : nouvelle mesure
  présente toutes les secondes (180/180). Écart moyen avec la vraie demande (Mbit/s, décalage de 1 s) :

  | Mesure | calme | montée | pointe | descente |
  |---|---|---|---|---|
  | ancienne (q0 + rejets) | 0,02 | 0,40 | 0,05 | 0,41 |
  | **nouvelle (entrée de s4)** | 0,03 | **0,10** | 0,04 | **0,12** |

  4 fois plus juste pendant la montée et la descente. Pertes vidéo à la pointe 18,6 % : normal, pas d'agent
  (même chiffre qu'à l'étape 1, 18,3 %). Délai au calme 28 ms : VM calme sans Firefox.
- **Le modèle actuel a été entraîné sur l'ancienne mesure** : il faut refaire la collecte (30 journées, ce qui
  fait aussi l'étape 2 « plus de données ») puis réentraîner avant de juger.

### Phase 12 – étape 2 : collecte de 30 journées et réentraînement (2026-12-20)
`sudo python3 topo.py ml5g collecte2 30 1` (graines 1 à 30, Firefox fermé), puis `ml/collecte.py` et
`ml/entrainer.py ml/donnees/exemples_collecte2.csv` (4 980 exemples). Ancien modèle gardé :
`ml/modele_foret_ancien.pkl`. Erreur de la prévision à 5 s, validation croisée par journée (Mbit/s) :

| Random Forest | total | calme | montée | pointe | descente | sous-estim. montée |
|---|---|---|---|---|---|---|
| avant (ancienne mesure, 12 journées) | 0,68 | 0,40 | 1,18 | 0,55 | 1,16 | 0,95 |
| nouvelle mesure, 12 journées (1-12) | 0,28 | 0,18 | 0,46 | 0,25 | 0,45 | – |
| nouvelle mesure, 20 journées (1-20) | 0,27 | 0,16 | 0,42 | 0,22 | 0,49 | – |
| **nouvelle mesure, 30 journées** | **0,25** | **0,15** | **0,42** | **0,20** | **0,46** | **0,32** |

- Erreur divisée par 2,7. **Presque tout vient de la nouvelle mesure** (0,68 → 0,28 à nombre de journées égal) ;
  passer de 12 à 30 journées n'apporte que 0,28 → 0,25. Inutile de collecter encore plus.
- La forêt reste la meilleure méthode (naïve 0,55, tendance 0,42, linéaire 0,40).
- Entrées utilisées : valeur actuelle 84 %, pente sur 5 s 15 %.
- Ce qui reste (≈ 0,4 en montée) : surtout le hasard du trafic (début de montée tiré au sort).
- Essais refaits (journée 100, Firefox fermé, Ryu relancé avant chaque essai, nouvelle mesure + nouveau modèle) :

  | Mode | pertes vidéo pointe | descente | total | délai vidéo pointe | délai transition | robot | best-effort calme/pointe |
  |---|---|---|---|---|---|---|---|
  | statique | 10,8 % | 3,7 % | 5,7 % | 1 567 ms | 831 ms | 0 % | 3,0 / 1,2 Mbit/s |
  | réactif | 0,0 % | 0,0 % | 0,0 % | 234 ms | 62 ms | 0 % | 2,92 / 0,22 Mbit/s |
  | **ML** | **0,0 %** | **0,0 %** | **0,0 %** | **67 ms** | **43 ms** | 0 % | 3,0 / 0,23 Mbit/s |

  **Le résultat d'hier se répète** (60 / 191 ms hier, 67 / 234 ms aujourd'hui) : 2e essai, même conclusion,
  délai de la vidéo à la pointe **3,5 fois plus bas avec le ML** qu'avec la règle réactive. Le nouveau modèle,
  plus précis, ne baisse pas davantage ce délai : le modèle d'hier prévoyait déjà la pointe assez tôt, et le délai
  restant vient de la pointe elle-même (~8,3 Mbit/s sur le fil, au-dessus des 7,5 garantis au maximum).
  Figure : `ml/figures/essais.png`.
  Figure de synthèse pour le rapport (barres + tableau) : `ml/figures/comparaison_essais.png`, créée par
  `.venv/bin/python -B ml/figure_comparaison.py` (lit `ml/resultats_essais.json`).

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

Tests (sans sudo) : `python3 -B test_slices.py && python3 -B test_step2.py && python3 -B test_phase5.py && python3 -B test_phase6.py && python3 -B test_phase7.py && python3 -B test_phase8.py && python3 -B test_api.py && python3 -B test_dashboard.py`

API REST (Ryu + `sudo python3 topo.py` lancés) : `curl localhost:8080/slices` ;
`curl -X PUT -d '{"min_mbps": 4, "max_mbps": 4}' localhost:8080/slices/embb` ; `curl -X DELETE localhost:8080/slices/mmtc`

Tableau de bord (mêmes conditions) : ouvrir http://127.0.0.1:8080/ dans Firefox.

Bonus : `sudo python3 topo.py panne5g` (Ryu SLICING=1) ; refus : `python3 qos_from_slices.py slices_refus.json --dry-run`

Voir les files sans les créer : `python3 qos_from_slices.py --dry-run`

## Limites (à écrire dans le rapport)
- Pas de vraie radio (UERANSIM simule gNB et UE).
- Seul le sens descendant (vers ran) est garanti par les files HTB.
- NAT, iptables et sysctl ne survivent pas au redémarrage.
- Isolation « douce » dans le transport (liens partagés, seule la file du goulot réserve du débit).
- La comparaison « sans / avec » ne sépare pas l'effet de la QoS seule de celui du slicing complet.
- Après une baisse de débit, la file HTB garde beaucoup de paquets en attente (environ 2 000) : retard élevé
  pendant le plafond, puis rattrapage au-dessus du débit envoyé quand le plafond remonte.
- API REST sans authentification (acceptable en local pour la démo) ; changements non sauvegardés dans le fichier.
- Les garanties HTB s'appliquent sur le fil : le surcoût GTP-U (jusqu'à × 1,9 pour les petits paquets) doit être prévu dans les minimums.
