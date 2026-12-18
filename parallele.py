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


BLOC_NON_SUPPORTE = set()   # adresses « toutes les cotes d'un coup » que PropLine refuse


def _en_bloc(get_json, demandes) -> dict:
    """Essaie d'avoir les cotes de TOUS les matchs en une seule requête (au lieu d'une par match).
    Plus rapide et 15 fois moins de requêtes sur ton forfait. Si PropLine ne l'accepte pas, on s'en souvient."""
    groupes = {}
    for u, p in demandes:
        if "/events/" in u and u.endswith("/odds"):
            base, reste = u.split("/events/", 1)
            groupes.setdefault((base, _cle("", p)[1]), (p, []))[1].append((reste[:-len("/odds")], u, p))
    reponses = {}
    for (base, _), (params, items) in groupes.items():
        if len(items) < 2 or (base, tuple(sorted(params))) in BLOC_NON_SUPPORTE:
            continue
        bloc = get_json(f"{base}/odds", params)
        if not isinstance(bloc, list) or not any(isinstance(e, dict) and e.get("bookmakers") is not None for e in bloc):
            BLOC_NON_SUPPORTE.add((base, tuple(sorted(params))))
            continue
        par_id = {str(e.get("id")): e for e in bloc if isinstance(e, dict)}
        for ev_id, u, p in items:
            if ev_id in par_id:
                reponses[_cle(u, p)] = par_id[ev_id]
    return reponses


def avance(get_json, demandes):
    """Lance toutes les demandes (d'un coup si possible, sinon en parallèle), puis renvoie un get_json
    qui répond tout de suite pour celles-là."""
    demandes = list({_cle(u, p): (u, p) for u, p in demandes}.values())
    reponses = _en_bloc(get_json, demandes) if demandes else {}
    restantes_ = [d for d in demandes if _cle(*d) not in reponses]
    if restantes_:
        with ThreadPoolExecutor(max_workers=TRAVAILLEURS) as ex:
            reponses.update(zip([_cle(u, p) for u, p in restantes_], ex.map(lambda d: get_json(*d), restantes_)))

    def get(url, params=None, *a, **k):
        c = _cle(url, params)
        if c in reponses:
            return reponses[c]          # même si c'est un échec : on ne redemande pas (ça doublait l'attente)
        return get_json(url, params, *a, **k)
    return get
