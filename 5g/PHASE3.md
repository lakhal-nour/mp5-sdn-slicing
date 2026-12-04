# Phase 3 – Configurations 5G pour Mininet

## Fichiers créés (par `python3 gen_5g_configs.py`, 11 fichiers)
- `cp/amf.yaml`, `cp/smf.yaml`, `cp/nssf.yaml` (hôte cp, 10.0.0.20)
- `upf/upf1.yaml`, `upf/upf2.yaml`, `upf/upf3.yaml` (10.0.0.11 / .12 / .13)
- `ran/gnb.yaml`, `ran/ue-embb.yaml`, `ran/ue-urllc.yaml`, `ran/ue-mmtc.yaml` (hôte ran, 10.0.0.1)
- `add_subscribers.sh` (22 abonnés ; fait un `reset` de la base : à lancer seulement dans cp)

Les autres NF (NRF, SCP, AUSF, UDM, UDR, PCF, BSF) gardent les fichiers de `/etc/open5gs`
(adresses 127.0.0.x, internes à l'hôte cp).

## Vérifications faites
- PyYAML 6.0.1 présent.
- Open5GS (diff des YAML normalisés avec `/etc/open5gs`) : ne changent que les adresses
  (AMF NGAP et SMF PFCP sur 10.0.0.20, PFCP/GTP-U de chaque UPF sur son IP), les S-NSSAI,
  les sessions/DNN, la liste des UPF du SMF et le fichier de log de chaque UPF.
  PLMN 999/70 et TAC 1 identiques aux originaux ; le NRF sert bien 999/70.
- UERANSIM (comparaison des noms de champs avec `open5gs-gnb.yaml` / `open5gs-ue.yaml`) :
  aucun champ perdu ; seul `sd` est ajouté, champ qui existe déjà dans l'UE d'origine.
- Cohérence :
  | DNN | SST/SD | UPF | Plage (SMF = UPF) |
  |---|---|---|---|
  | embb | 1 / 000001 | 10.0.0.11 | 10.45.0.0/16 |
  | urllc | 2 / 000001 | 10.0.0.12 | 10.46.0.0/16 |
  | mmtc | 3 / 000001 | 10.0.0.13 | 10.47.0.0/16 |
  AMF, gNB, UE et abonnés utilisent les mêmes PLMN, TAC, SST et SD (SD = 1 en nombre pour
  UERANSIM, '000001' en texte pour Open5GS).
- `add_subscribers.sh` : 22 appels `add_ue_with_slice` (7 arguments, conforme à open5gs-dbctl),
  syntaxe bash vérifiée (`bash -n`). Non exécuté.

## Correction
- La ligne de comptage finale utilisait `showfiltered | grep -c imsi` : mongosh n'affiche que
  20 documents, donc elle aurait annoncé 20 abonnés au lieu de 22. Remplacée dans
  `gen_5g_configs.py` par `db.subscribers.countDocuments()`, puis fichiers régénérés.

## À tester en phase 4 (dans Mininet)
- Démarrage réel des NF dans l'hôte cp (adresses 127.0.0.x sur le `lo` de l'hôte, MongoDB avec dbpath séparé).
- Connexion N2 gNB → AMF (10.0.0.20:38412) et association PFCP SMF ↔ 3 UPF.
- Chaque UE reçoit une IP de la bonne plage, via le bon UPF (ogstun + ip_forward dans chaque UPF).
- `nr-ue -n 20` avec `ue-mmtc.yaml` : IMSI 101 à 120 tous enregistrés.
- Routes de srv vers 10.45/16, 10.46/16 et 10.47/16 via les UPF.
