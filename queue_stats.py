# -*- coding: utf-8 -*-
"""
MP5 - Debit par slice a partir des compteurs des files du goulot.

Chaque seconde, Ryu demande a s1 les statistiques des files de son port goulot
(message OpenFlow "queue stats"). Le switch repond, pour chaque file, avec des
compteurs qui ne font qu'augmenter depuis la creation de la file :
  - tx_bytes  : octets envoyes par la file (en-tetes compris : debit "sur le fil") ;
  - tx_errors : paquets rejetes par la file (file pleine).
Une file = une slice, donc le debit d'une slice est :
    (tx_bytes maintenant - tx_bytes avant) x 8 / duree    en bit/s.

Bibliotheque standard uniquement (utilisable dans Ryu et dans les tests).
"""


class QueueRates(object):
    """Transforme des compteurs cumules en debits (Mbit/s) et rejets (paquets/s)."""

    def __init__(self):
        self.prev = {}      # file -> (tx_bytes, tx_errors, instant)

    def update(self, counters, t):
        """counters = {file: (tx_bytes, tx_errors)}, t = instant de la mesure (s).
        Renvoie un point {"t", "mbps": {file: Mbit/s}, "drops": {file: paquets/s}},
        ou None a la premiere mesure (il faut deux mesures pour une difference)."""
        mbps, drops = {}, {}
        for q, (tx_bytes, tx_errors) in counters.items():
            old = self.prev.get(q)
            self.prev[q] = (tx_bytes, tx_errors, t)
            if old is None:
                continue
            dt = t - old[2]
            if dt <= 0:
                continue
            d_bytes = tx_bytes - old[0]
            d_err = tx_errors - old[1]
            if d_bytes < 0 or d_err < 0:
                # compteurs remis a zero (files recreees) : on repart de cette mesure
                continue
            mbps[q] = round(d_bytes * 8 / dt / 1e6, 3)
            drops[q] = round(d_err / dt, 1)
        if not mbps:
            return None
        return {"t": round(t, 3), "mbps": mbps, "drops": drops}
