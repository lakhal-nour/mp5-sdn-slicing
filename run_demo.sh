#!/bin/bash
# MP5 - SDN & 5G Slicing : lance toute la demo automatiquement.
#
#   1. test AVEC slicing  (Ryu lance avec SLICING=1)
#   2. test SANS slicing  (Ryu lance avec SLICING=0)
#   3. rapport de comparaison (rapport.py -> rapport.md)
#
# Utilisation : sudo ./run_demo.sh
set -u

DIR="$(cd "$(dirname "$0")" && pwd)"   # dossier du projet
LOGS="$DIR/logs"                         # journaux de chaque test
NOM=mp5-ryu                              # nom du conteneur Ryu

if [ "$(id -u)" -ne 0 ]; then
    echo "Lance le script avec sudo : sudo ./run_demo.sh"
    exit 1
fi
mkdir -p "$LOGS"

# Supprime tout ce qu'un essai precedent a pu laisser.
# A faire AVANT de lancer Ryu : "mn -c" arrete aussi ryu-manager.
nettoyer() {
    docker rm -f "$NOM" >/dev/null 2>&1
    mn -c >/dev/null 2>&1
    ovs-vsctl --all destroy qos -- --all destroy queue >/dev/null 2>&1
}

# Lance Ryu en arriere-plan, puis attend qu'il ecoute sur le port 6653.
lancer_ryu() {
    docker run -d --rm --name "$NOM" --network host -e SLICING="$1" -e SLICES_FILE=/app/slices_v1.json \
        -v "$DIR":/app ryu-sdn ryu-manager slicing.py >/dev/null || return 1
    for _ in $(seq 1 30); do
        if ss -ltn | grep -q ':6653 '; then
            return 0
        fi
        sleep 1
    done
    echo "!!! Ryu n'ecoute pas sur le port 6653 apres 30 s :"
    docker logs "$NOM"
    return 1
}

# Sauvegarde le journal de Ryu puis arrete le conteneur.
arreter_ryu() {
    docker logs "$NOM" > "$LOGS/ryu_$1.log" 2>&1
    docker stop "$NOM" >/dev/null 2>&1
}

# En cas d'arret (fin normale, erreur ou Ctrl+C), on nettoie toujours.
trap nettoyer EXIT

rm -f "$DIR"/resultats_avec.json "$DIR"/resultats_sans.json

for MODE in avec sans; do
    if [ "$MODE" = avec ]; then SLICING=1; else SLICING=0; fi
    echo
    echo "=================== Test $MODE slicing ==================="
    nettoyer
    echo "*** Lancement de Ryu (SLICING=$SLICING)"
    lancer_ryu "$SLICING" || exit 1
    python3 "$DIR/topo_v1.py" test "$MODE" 2>&1 | tee "$LOGS/topo_$MODE.log"
    arreter_ryu "$MODE"
done

echo
echo "=================== Rapport ==================="
python3 "$DIR/rapport.py"
STATUT=$?

# Les fichiers crees avec sudo appartiennent a root : on les rend a l'utilisateur.
if [ -n "${SUDO_USER:-}" ]; then
    chown -R "$SUDO_USER": "$LOGS" "$DIR"/resultats* "$DIR/rapport.md" 2>/dev/null
fi
echo "Journaux : $LOGS   Rapport : $DIR/rapport.md"
exit $STATUT
