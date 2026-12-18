"""Demande plusieurs cotes à la fois (au lieu d'une par une) : beaucoup plus rapide."""
from concurrent.futures import ThreadPoolExecutor

TRAVAILLEURS = 4


def _cle(url, params):
    return url, tuple(sorted((params or {}).items()))


def avance(get_json, demandes):
    """Lance toutes les demandes en parallèle, puis renvoie un get_json qui répond tout de suite
    pour celles-là (et fait une vraie demande pour les autres)."""
    demandes = list({_cle(u, p): (u, p) for u, p in demandes}.values())
    if demandes:
        with ThreadPoolExecutor(max_workers=TRAVAILLEURS) as ex:
            reponses = dict(zip([_cle(u, p) for u, p in demandes], ex.map(lambda d: get_json(*d), demandes)))
    else:
        reponses = {}

    def get(url, params=None, *a, **k):
        c = _cle(url, params)
        if c in reponses and reponses[c] is not None:
            return reponses[c]
        return get_json(url, params, *a, **k)
    return get
