# MP5 - SDN & 5G Slicing

Demo de network slicing avec Mininet, Open vSwitch et un controleur Ryu.

## Fichiers

| Fichier | Role |
|---|---|
| `Dockerfile` | Construit l'image Docker qui contient Ryu (Python 3.9) |
| `topo.py` | Cree le reseau Mininet (3 hotes, 4 switches, 1 serveur) et lance le test |
| `qos.sh` | Cree les 3 files d'attente sur le lien s4 -> serveur (appele par `topo.py`) |
| `slicing.py` | Controleur Ryu : classe les flux, choisit chemin et file, installe les regles |
| `run_demo.sh` | Lance toute la demo : test avec slicing, test sans, rapport |
| `rapport.py` | Compare les deux tests, verifie les objectifs, genere `rapport.md` |

## Installation (une seule fois)

    sudo apt update
    sudo apt install -y mininet openvswitch-switch iperf3 docker.io
    sudo systemctl enable --now openvswitch-switch
    sudo usermod -aG docker $USER      # puis se deconnecter / reconnecter
    cd ~/sdn && docker build -t ryu-sdn .

## Lancement automatique (recommande)

    cd ~/sdn && sudo ./run_demo.sh

Le script nettoie, lance Ryu dans Docker, fait le test avec puis sans slicing,
sauvegarde les journaux dans `logs/` et genere `rapport.md`.

## Lancement manuel (l'ordre est important)

0. Nettoyer AVANT de lancer Ryu (`mn -c` arrete aussi Ryu) :

       sudo mn -c
       sudo ovs-vsctl --all destroy qos -- --all destroy queue

1. Terminal 1, le controleur (le laisser tourner) :

       docker run -it --rm --network host -e SLICING=1 -v ~/sdn:/app ryu-sdn ryu-manager slicing.py

2. Terminal 2, le reseau et le test :

       cd ~/sdn && sudo python3 topo.py test avec

3. Comparaison sans slicing : arreter Ryu (Ctrl+C), le relancer avec
   `-e SLICING=0`, puis `sudo python3 topo.py test sans`.

Les resultats s'ajoutent dans `resultats.txt`.

## Mode interactif

`sudo python3 topo.py` ouvre l'invite `mininet>`. Commandes utiles :

    pingall
    sh ovs-ofctl -O OpenFlow13 dump-flows s1     # regles installees par Ryu
    sh ovs-vsctl list queue                      # les 3 files et leurs debits
    sh ovs-appctl qos/show s4-eth3               # paquets passes par file
    hvid iperf3 -c 10.0.0.4 -p 5004 -u -b 6M -t 10   (apres : srv iperf3 -s -p 5004 &)

## Reseau

    hvid 10.0.0.1 --+                +-- s2 --+
    hiot 10.0.0.2 --+-- s1 ----------+        +-- s4 -- srv 10.0.0.4
    hbe  10.0.0.3 --+                +-- s3 --+

| Slice | Regle | Chemin | File (lien s4 -> srv, 10 Mbit/s) |
|---|---|---|---|
| Video | port 5004 | s1-s2-s4 | q0, 6 Mbit/s garantis |
| IoT | port 1883 | s1-s3-s4 | q1, 1 Mbit/s garanti |
| Best-effort | le reste | s1-s3-s4 | q2, 3 Mbit/s maximum |
