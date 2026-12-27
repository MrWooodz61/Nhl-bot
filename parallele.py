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
        # accepté seulement s'il contient de VRAIES cotes (log du 18 déc. : sinon, aucun pari affiché)
        if not isinstance(bloc, list) or not any(isinstance(e, dict) and e.get("bookmakers") for e in bloc):
            BLOC_NON_SUPPORTE.add((base, tuple(sorted(params))))
            continue
        par_id = {str(e.get("id")): e for e in bloc if isinstance(e, dict) and e.get("bookmakers")}
        for ev_id, u, p in items:
            if ev_id in par_id:          # match sans cotes dans le bloc : redemandé seul, plus bas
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


# ---------------------------------------------------------------- cotes en arrière-plan
# Les cotes PropLine sont lentes à recevoir (jusqu'à 1-2 min par sport, log du 18 déc.).
# Au lieu de te faire attendre à chaque fois, l'app te montre tout de suite les dernières cotes
# reçues, et va chercher les nouvelles en arrière-plan quand elles ont plus de « ttl » secondes.
import threading
import time as _time

_MAGASIN: dict = {}        # clé -> (moment, valeur)


def lecture_seule() -> bool:
    """Vrai pour un visiteur (ex. Gab) : il voit tout, mais ne déclenche aucune analyse, aucune requête
    PropLine et aucune sauvegarde. Les tâches en arrière-plan (lancées par le propriétaire) ne sont jamais bloquées."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        if get_script_run_ctx() is None:
            return False
        import streamlit as st
        return bool(st.session_state.get("lecture_seule", False))
    except Exception:
        return False
_EN_COURS: set = set()
_VERROU = threading.Lock()
_AGES: dict = {}           # session -> [(âge en s, ttl)] des cotes montrées pendant cette analyse
ATTENTE_ROBOT = 90        # secondes : le robot attend au plus ça pour chaque groupe de cotes trop vieilles (sa page a 6 min)
VIEILLE_MIN = 30 * 60      # des cotes de plus de 30 min (et de plus de 1,5 × leur ttl) sont « vieilles »


def _session() -> str | None:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        ctx = get_script_run_ctx()
        return ctx.session_id if ctx else None
    except Exception:
        return None


def est_robot() -> bool:
    """Vrai seulement pour la page ouverte par le robot (robot=1), jamais pour un visiteur ni pour Jérémy."""
    try:
        import streamlit as st
        return _session() is not None and not lecture_seule() and str(st.query_params.get("robot") or "") == "1"
    except Exception:
        return False


def nouvelle_page() -> None:
    """Au début de chaque chargement de la page."""
    s = _session()
    if s:
        _AGES[s] = []


def _noter_age(age: float, ttl: float) -> None:
    s = _session()
    if s:
        _AGES.setdefault(s, []).append((age, ttl))


def age_cotes() -> float | None:
    """Âge (secondes) des plus vieilles cotes utilisées dans cette analyse."""
    lst = _AGES.get(_session() or "", [])
    return max(a for a, _ in lst) if lst else None


def cotes_vieilles() -> float | None:
    """Âge en minutes si des cotes trop vieilles ont servi à l'analyse, sinon None."""
    lst = _AGES.get(_session() or "", [])
    vieux = [a for a, t in lst if a > max(VIEILLE_MIN, 1.5 * t)]
    return max(vieux) / 60 if vieux else None


def _vide(v) -> bool:
    try:
        return v is None or len(v) == 0
    except TypeError:
        return v is None


def en_arriere_plan(ttl: float, texte: str = "Chargement des cotes…"):
    def deco(fn):
        def cle_de(args, kwargs):
            a = tuple(x for x in args if not callable(x))
            k = tuple(sorted((n, v) for n, v in kwargs.items() if not n.startswith("_") and not callable(v)))
            return (fn.__module__, fn.__name__, a, k)

        def lancer(cle, args, kwargs):
            def job():
                try:
                    neuf = fn(*args, **kwargs)
                    with _VERROU:
                        ancien = _MAGASIN.get(cle)
                        # on ne remplace pas de bonnes cotes par du vide (ex. forfait épuisé)
                        if not (_vide(neuf) and ancien is not None and not _vide(ancien[1])):
                            _MAGASIN[cle] = (_time.time(), neuf)
                except Exception as err:
                    print(f"[arriere-plan] {fn.__name__} : {err}", flush=True)
                finally:
                    with _VERROU:
                        _EN_COURS.discard(cle)
            threading.Thread(target=job, daemon=True).start()

        def wrapper(*args, **kwargs):
            cle = cle_de(args, kwargs)
            v = _MAGASIN.get(cle)
            if lecture_seule():                # visiteur : seulement les cotes déjà reçues
                if v is not None:
                    return v[1]
                import pandas as pd
                return pd.DataFrame()
            if v is None:                      # première fois : il faut attendre
                try:
                    import streamlit as st
                    attente = st.spinner(texte)
                except Exception:
                    attente = None
                if attente is not None:        # une seule requête, même si la fonction plante
                    with attente:
                        valeur = fn(*args, **kwargs)
                else:
                    valeur = fn(*args, **kwargs)
                _MAGASIN[cle] = (_time.time(), valeur)
                _noter_age(0.0, ttl)
                return valeur
            age_ = _time.time() - v[0]
            n = restantes()
            economie = n is not None and n < 150      # forfait presque vide : on garde les cotes qu'on a
            if age_ > ttl * (4 if economie else 1):
                with _VERROU:
                    deja = cle in _EN_COURS
                    if not deja:
                        _EN_COURS.add(cle)
                if not deja:
                    lancer(cle, args, kwargs)
                # 27 déc. : le robot ne recharge pas la page. Avec de vieilles cotes, il ne notait donc rien (26 déc., 14 h 11 :
                # 3 paris LNH trouvés, aucun enregistré). Il attend maintenant les nouvelles. Si elles n'arrivent pas : rien n'est noté.
                if est_robot() and age_ > max(VIEILLE_MIN, 1.5 * ttl):
                    limite = _time.monotonic() + ATTENTE_ROBOT
                    while cle in _EN_COURS and _time.monotonic() < limite:
                        _time.sleep(0.2)
                    v = _MAGASIN.get(cle) or v
            _noter_age(_time.time() - v[0], ttl)
            return v[1]

        def clear():
            if lecture_seule():
                return
            with _VERROU:
                for c in [c for c in _MAGASIN if c[0] == fn.__module__ and c[1] == fn.__name__]:
                    del _MAGASIN[c]

        def age(*args, **kwargs):
            v = _MAGASIN.get(cle_de(args, kwargs))
            return None if v is None else _time.time() - v[0]

        wrapper.clear, wrapper.age, wrapper.__name__ = clear, age, fn.__name__
        return wrapper
    return deco
