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
| 7 | 5G dans Mininet ; mesures 5G seule vs 5G + Ryu | ⬜ | |
| 8 | Bonus : panne de s2, refus d'admission | ⬜ | |

**Prochaine étape :** phase 7 (lancer Open5GS + UERANSIM dans les hôtes Mininet, saturer le lien avec hbe, mesurer sans Ryu / avec Ryu).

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

## Comment relancer

Partie 1 : `sudo ./run_demo.sh` (topo_v1.py + slices_v1.json, mesures avec et sans slicing).

Partie 2 (ordre à respecter, ne jamais lancer `sudo mn -c` après Ryu) :
```
sudo mn -c
sudo ovs-vsctl --all destroy qos -- --all destroy queue
docker run --rm --network host -e SLICING=1 -v ~/sdn:/app ryu-sdn ryu-manager slicing.py 2>&1 | tee ~/sdn/ryu.log
sudo python3 topo.py          # ou : sudo python3 topo.py seul (sans Ryu)
```
Tests (sans sudo) : `python3 test_slices.py && python3 test_step2.py && python3 test_phase5.py && python3 test_phase6.py`

Voir les files sans les créer : `python3 qos_from_slices.py --dry-run`

## Limites (à écrire dans le rapport)
- Pas de vraie radio (UERANSIM simule gNB et UE).
- Seul le sens descendant (vers ran) est garanti par les files HTB.
- NAT, iptables et sysctl ne survivent pas au redémarrage.
