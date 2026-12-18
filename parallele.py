"""Demande plusieurs cotes à la fois (au lieu d'une par une) : beaucoup plus rapide."""
from concurrent.futures import ThreadPoolExecutor

TRAVAILLEURS = 2          # PropLine refuse les rafales (« burst limit ») : 2 à la fois
ETAT = {"jour_epuise": None,   # jour UTC où le forfait PropLine a été épuisé
        "restantes": None, "jour_restantes": None}   # requêtes PropLine qui restent (dernière réponse vue)


def noter_restantes(entetes) -> None:
    """Lit le compteur que PropLine renvoie avec chaque réponse."""
    for cle in ("x-requests-remaining", "X-Requests-Remaining", "x-ratelimit-remaining", "X-RateLimit-Remaining"):
        v = entetes.get(cle) if entetes is not None else None
        if v not in (None, ""):
            try:
                ETAT["restantes"], ETAT["jour_restantes"] = int(float(v)), _jour_utc()
            except ValueError:
                pass
            return


def restantes():
    """Requêtes restantes aujourd'hui, ou None si on ne le sait pas encore."""
    if quota_epuise():
        return 0
    return ETAT["restantes"] if ETAT["jour_restantes"] == _jour_utc() else None


def _jour_utc():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).date().isoformat()


def quota_epuise() -> bool:
    return ETAT["jour_epuise"] == _jour_utc()     # le forfait revient à minuit UTC (19 h au Québec)


def marquer_epuise() -> None:
    ETAT["jour_epuise"] = _jour_utc()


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
