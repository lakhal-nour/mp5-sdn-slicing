# MP5 - Rapport de test automatique

Genere le 2026-11-23 a 09:44 par `run_demo.sh`.

Scenario : video 6 Mbit/s, IoT 0,5 Mbit/s et best-effort 20 Mbit/s en meme temps, pendant 15 s, sur un lien de 10 Mbit/s.

Test avec slicing : 2026-11-23 09:43:23. Test sans slicing : 2026-11-23 09:44:16.

## Comparaison

| Slice | Recu avec | Recu sans | Pertes avec | Pertes sans | Gigue avec | Gigue sans |
| --- | --- | --- | --- | --- | --- | --- |
| Video | 5,99 Mbit/s | 1,96 Mbit/s | 0,00 % | 64,80 % | 1,94 ms | 1,92 ms |
| IoT | 0,50 Mbit/s | 0,16 Mbit/s | 0,00 % | 64,60 % | 1,14 ms | 2,58 ms |
| Best-effort | 2,84 Mbit/s | 7,18 Mbit/s | 82,00 % | 61,40 % | 2,39 ms | 1,98 ms |

## Verifications

- [x] Connectivite complete (pingall, test avec)
- [x] Connectivite complete (pingall, test sans)
- [x] Video avec slicing : au moins 5,4 Mbit/s (90 % de 6)
- [x] Video avec slicing : moins de 1 % de pertes
- [x] IoT avec slicing : moins de 1 % de pertes
- [x] Best-effort avec slicing : sous son plafond de 3 Mbit/s
- [x] Le slicing reduit les pertes de la video

**7/7 verifications reussies.**

Journaux detailles : dossier `logs/`.
