#!/bin/bash
# MP5 - Cree les 3 files d'attente (QoS) sur le lien s4 -> serveur.
# Ce lien est le goulot : 10 Mbit/s au total.
#   q0 = video        : au moins 6 Mbit/s garantis
#   q1 = IoT          : au moins 1 Mbit/s garanti
#   q2 = best-effort  : au plus 3 Mbit/s
PORT=${1:-s4-eth3}

ovs-vsctl -- set port "$PORT" qos=@qos \
  -- --id=@qos create qos type=linux-htb other-config:max-rate=10000000 \
       queues:0=@q0 queues:1=@q1 queues:2=@q2 \
  -- --id=@q0 create queue other-config:min-rate=6000000 other-config:max-rate=10000000 \
  -- --id=@q1 create queue other-config:min-rate=1000000 other-config:max-rate=2000000 \
  -- --id=@q2 create queue other-config:min-rate=1000000 other-config:max-rate=3000000 \
  > /dev/null && echo "*** QoS : 3 files creees sur $PORT (q0 video, q1 IoT, q2 best-effort)"
