"""OddsPapi (oddspapi.io) : test des cotes bet365.

Plan gratuit = 250 requêtes PAR MOIS. Ce module ne fait rien tout seul : il est appelé seulement
quand tu appuies sur le bouton de test (4 requêtes la 1re fois, puis 1 par test grâce à la mémoire).
"""
import functools
import time

import requests
import streamlit as st

BASE = "https://api.oddspapi.io/v4"
SPORTS = {"LNH": (15, "nhl"), "NBA": (11, "nba"), "NFL": (14, "nfl")}
_COMPTE = {"utilisees": 0}


FICHIER_COMPTEUR = "cache_oddspapi_compteur.csv"
LIMITE_MOIS = 250


def _mois() -> str:
    """Mois en heure UTC : le forfait gratuit recommence le 1er du mois à minuit UTC (19 h la veille ici)."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m")


_CACHE_COMPTE: dict = {}


def utilisees_ce_mois() -> int:
    """Requêtes OddsPapi utilisées ce mois-ci (gardé sur GitHub, survit aux reboots). Relu au plus aux 5 min."""
    c = _CACHE_COMPTE.get(_mois())
    if c and time.time() - c[1] < 300:
        return c[0]
    n = _lire_compte()
    _CACHE_COMPTE[_mois()] = (n, time.time())
    return n


def _lire_compte() -> int:
    try:
        import memoire
        df, _ = memoire.lire(FICHIER_COMPTEUR)
        if df.empty or "mois" not in df:
            return 0
        d = df[df["mois"].astype(str) == _mois()]
        return int(d["requetes"].iloc[0]) if len(d) else 0
    except Exception:
        return 0


def _entier(x, defaut=None):
    try:
        return int(float(x))
    except (TypeError, ValueError, OverflowError):
        return defaut


def _ligne_du_mois(df, mois: str) -> dict:
    if df is None or df.empty or "mois" not in df:
        return {}
    d = df[df["mois"].astype(str) == mois]
    return d.iloc[0].to_dict() if len(d) else {}


def _sauver_compte(df, sha, mois: str, total: int, base: int, reel) -> None:
    import memoire
    import pandas as pd
    autres = df[df["mois"].astype(str) != mois] if not df.empty and "mois" in df else pd.DataFrame()
    neuf = pd.concat([autres, pd.DataFrame([{"mois": mois, "requetes": int(total), "base": int(base), "reel": reel}])],
                     ignore_index=True)
    memoire.ecrire(FICHIER_COMPTEUR, neuf, sha)
    _CACHE_COMPTE[mois] = (int(total), time.time())


def _compter(n: int = 1, fixer: int | None = None) -> None:
    try:
        import memoire
        df, sha = memoire.lire(FICHIER_COMPTEUR)
        mois = _mois()
        l = _ligne_du_mois(df, mois)
        base, reel = _entier(l.get("base"), 0), _entier(l.get("reel"))
        total = fixer if fixer is not None else _entier(l.get("requetes"), 0) + n
        _sauver_compte(df, sha, mois, total, base, None if reel is None else reel + n)
    except Exception as err:
        print(f"[oddspapi] compteur pas sauvegardé : {type(err).__name__}", flush=True)


_RECALE = {"t": 0.0}
RECALER_S = 10 * 60


def _recaler(cle: str) -> None:
    """24 déc. : notre compteur disait 73, le vrai compte était 133. On lit donc le vrai chiffre chez OddsPapi (« account »,
    gratuit : ne compte pas dans les 250), au plus aux 10 minutes. Si la lecture rate, on garde notre compteur.
    « base » : si leur total ne repart pas à zéro au changement de mois, on compte à partir du total de ce moment-là."""
    if time.time() - _RECALE["t"] < RECALER_S:
        return
    _RECALE["t"] = time.time()
    try:
        r = requests.get(f"{BASE}/account", params={"apiKey": cle}, timeout=15)
        subs = (r.json() or {}).get("subscriptions") or [] if r.status_code == 200 else []
        subs = [x for x in subs if x.get("is_active") is not False] or subs
        reel = _entier(subs[0].get("request_count")) if subs else None
        if reel is None or reel < 0:
            print(f"[oddspapi] vrai compte illisible (réponse {r.status_code}) : on garde notre compteur", flush=True)
            return
        import memoire
        df, sha = memoire.lire(FICHIER_COMPTEUR)
        mois = _mois()
        l = _ligne_du_mois(df, mois)
        if _entier(l.get("reel")) is not None:
            base = _entier(l.get("base"), 0)
        else:                           # premier recalage du mois
            avant = df[df["mois"].astype(str) != mois] if not df.empty and {"mois", "reel"} <= set(df.columns) else df.iloc[0:0]
            dernier = _entier(avant["reel"].iloc[-1]) if len(avant) else None
            base = reel if dernier is not None and reel >= dernier > 0 else 0
        if reel < base:
            base = 0
        total = reel - base
        if not l or _entier(l.get("requetes")) != total or _entier(l.get("reel")) != reel:
            print(f"[oddspapi] compteur recalé : {_entier(l.get('requetes'), 0)} -> {total} (vrai compte)", flush=True)
            _sauver_compte(df, sha, mois, total, base, reel)
        else:
            _CACHE_COMPTE[mois] = (total, time.time())
    except Exception as err:            # jamais le texte de l'erreur : il contient l'adresse avec la clé
        print(f"[oddspapi] vrai compte pas lu : {type(err).__name__}", flush=True)


def reserve(maintenant=None) -> int:
    """Lectures gardées de côté : 5. 31 déc. (accord de Jérémy) : 0 le dernier jour du mois (heure UTC, comme le forfait),
    parce que ce qui reste est perdu à minuit UTC, quand le compteur repart à zéro."""
    from datetime import datetime, timedelta, timezone
    m = maintenant or datetime.now(timezone.utc)
    return 0 if (m + timedelta(days=1)).month != m.month else 5


def _get(chemin: str, cle: str, **params):
    if utilisees_ce_mois() >= LIMITE_MOIS - reserve():
        raise RuntimeError(f"limite du mois presque atteinte ({LIMITE_MOIS} requêtes) : on arrête jusqu'au mois prochain")
    params["apiKey"] = cle
    for essai in range(2):
        r = requests.get(f"{BASE}/{chemin}", params=params, timeout=30)
        _COMPTE["utilisees"] += 1
        # le site dit parfois combien il en reste : on se recale dessus
        reste = next((v for k, v in r.headers.items() if "remaining" in k.lower()), None)
        try:
            _compter(fixer=LIMITE_MOIS - int(reste)) if reste is not None else _compter(1)
        except ValueError:
            _compter(1)
        texte = r.text[:300].lower()
        trop_vite = r.status_code == 429 and any(m in texte for m in ("rate_limit", "rate limit"))   # pas le forfait du mois
        if r.status_code in (401, 402, 403, 429) and not trop_vite and any(m in texte for m in ("limit", "quota", "exceed", "plan")):
            _compter(fixer=LIMITE_MOIS)      # forfait du mois épuisé : on n'essaie plus avant le mois prochain
            raise RuntimeError("forfait OddsPapi du mois épuisé")
        if r.status_code == 429 and essai == 0:
            time.sleep(1.5)
            continue
        if r.status_code != 200:
            raise RuntimeError(f"{chemin} : erreur {r.status_code} · {r.text[:200]}")
        return r.json()
    raise RuntimeError(f"{chemin} : trop de demandes")


@st.cache_resource(ttl=7 * 24 * 3600, show_spinner=False)
def _ligue(cle: str, sport_id: int, mot: str) -> tuple[int, str]:
    """ID de la ligue (NHL, NBA, NFL). Gardé 7 jours : 1 requête par semaine."""
    lst = _get("tournaments", cle, sportId=sport_id)
    for t in lst:
        nom = f"{t.get('tournamentSlug', '')} {t.get('tournamentName', '')}".lower()
        if mot in nom.split() or nom.startswith(mot) or f" {mot}" in nom:
            return int(t["tournamentId"]), str(t.get("tournamentName"))
    raise RuntimeError(f"Ligue « {mot} » introuvable : " + ", ".join(str(t.get("tournamentName")) for t in lst[:15]))


@st.cache_resource(ttl=7 * 24 * 3600, show_spinner=False)
def _marches(cle: str) -> dict:
    """{marketId: info}. Gardé 7 jours : 1 requête par semaine."""
    return {int(m["marketId"]): m for m in _get("markets", cle)}


@st.cache_data(ttl=10 * 3600, show_spinner=False)      # 24 déc. : 3 h -> 10 h, pour épargner 1 ou 2 requêtes par sport et par jour
def _matchs(cle: str, ligue: int) -> dict:
    """{fixtureId: 'VIS @ DOM'} des matchs à venir. Gardé 10 h."""
    lst = _get("fixtures", cle, tournamentId=ligue, statusId=0)
    out = {}
    for f in lst:
        a = f.get("participant2Abbr") or f.get("participant2ShortName") or f.get("participant2Name")
        h = f.get("participant1Abbr") or f.get("participant1ShortName") or f.get("participant1Name")
        out[str(f["fixtureId"])] = (f"{a} @ {h}", f.get("participant1Name"), f.get("participant2Name"), f.get("startTime"))
    return out


def tester(cle: str, sport: str = "LNH", site: str = "bet365") -> tuple[list[dict], dict]:
    """Ce que le bot reçoit de bet365 : gagnants, totaux et quelques props, pour comparer avec ton app.
    Utilise la même lecture que le bot (pas de requête de plus si elle est déjà faite aujourd'hui)."""
    _COMPTE["utilisees"] = 0
    lst = _gagnants(cle, sport, str(_dt.now(_ZI("America/Toronto")).date()))
    lignes, n_tot, n_props, n_ec, types = [], 0, 0, {}, {}   # n_ec : match -> lignes d'écart
    for ev in lst:
        nom = f"{ev['noms'][1]} @ {ev['noms'][0]}"
        for eq, d in ev["prix"].items():
            lignes.append({"Match": nom, "Type": "Gagnant", "Pari": eq, "Cote décimale": d, "Américaine": _us(d)})
        for l in ev["lignes"]:
            if not l["prop"]:
                k = f"{l['type']} / {l['periode'] or '-'}"
                types[k] = types.get(k, 0) + 1
            if l["type"] == "totals" and not l["prop"] and l["periode"] in ("result", "fulltime", ""):
                n_tot += 1
                if l["principale"]:
                    lignes.append({"Match": nom, "Type": "Total", "Pari": f"{l['issue']} {l['ligne']}",
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
            elif _est_ecart(l) and l["ligne"] is not None:
                n_ec.setdefault(nom, []).append(l)
            elif l["prop"]:
                n_props += 1
                if n_props <= 15:
                    lignes.append({"Match": nom, "Type": f"Prop ({l['type']})",
                                   "Pari": f"{l['joueur']} · {l['issue']} {l['ligne'] if l['ligne'] else ''}".strip(),
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
    for nom, ls in n_ec.items():
        for cote in ("1", "Home", "2", "Away"):
            proches = sorted([l for l in ls if l["issue"] == cote], key=lambda l: abs(l["prix"] - 1.91))[:2]
            for l in proches:
                lignes.append({"Match": nom, "Type": f"Écart ({l['type']})", "Pari": f"côté {l['issue']} · handicap {l['ligne']:+g}",
                               "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
    resume = {"ligue": sport, "matchs": len(lst), "sites": [site], "marchés": n_tot, "props": n_props,
              "requêtes": _COMPTE["utilisees"],
              "types": dict(sorted(types.items(), key=lambda kv: -kv[1]))}
    return lignes, resume


# ---------------------------------------------------------------------------
# Cotes bet365 « gagnant du match » utilisées par le bot (vérifiées le 19 déc. : 2,41 vs 2,42 dans l'app)
# Budget : 1 requête par sport et par jour, à partir de midi (environ 90 à 120 par mois avec les tests).
# ---------------------------------------------------------------------------
import unicodedata as _ud
from datetime import datetime as _dt
from zoneinfo import ZoneInfo as _ZI


def _n(s) -> str:
    s = _ud.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum() or c == " ").strip()


FICHIER_NUMEROS = "cache_numeros_joueurs.csv"


def noter_numeros(sport: str, evts: list) -> int:
    """24 déc. (demande de Jérémy) : note le numéro OddsPapi et le nom de chaque joueur vu dans une lecture déjà faite
    (aucune requête de plus). Sert aux études sur les anciennes cotes, qui donnent seulement les numéros. Ne change ni les
    chances, ni les mises, et ne fait jamais planter la lecture. Renvoie le nombre de nouveaux joueurs."""
    try:
        import memoire
        import pandas as pd
        vus = {}
        for ev in evts or []:
            for b in ((ev or {}).get("bookmakerOdds") or {}).values():
                for mk in (b.get("markets") or {}).values():
                    for oc in (mk.get("outcomes") or {}).values():
                        for pid, pl in (oc.get("players") or {}).items():
                            nom = " ".join(str((pl or {}).get("playerName") or "").split())
                            if nom and str(pid).isdigit() and int(pid) > 0:
                                vus[str(int(pid))] = nom
        if not vus:
            return 0
        df, sha = memoire.lire(FICHIER_NUMEROS)
        if df is None or df.empty or not {"sport", "numero", "nom"} <= set(df.columns):
            if sha:                      # le fichier existe mais il est illisible : on n'écrase rien
                return 0
            df = pd.DataFrame(columns=["sport", "numero", "nom", "vu_le"])
        connus = {(str(a), memoire.texte_id(n)) for a, n in zip(df["sport"], df["numero"])}
        jour = _dt.now(_ZI("America/Toronto")).date().isoformat()
        neufs = [{"sport": sport, "numero": n, "nom": x, "vu_le": jour} for n, x in sorted(vus.items()) if (sport, n) not in connus]
        if neufs:
            memoire.ecrire(FICHIER_NUMEROS, pd.concat([df, pd.DataFrame(neufs)], ignore_index=True), sha)
            print(f"[oddspapi] {sport} : {len(neufs)} nouveaux numéros de joueurs notés", flush=True)
        return len(neufs)
    except Exception as err:
        print(f"[oddspapi] numéros pas notés : {type(err).__name__}", flush=True)
        return 0


FICHIER_MATCHS = "cache_matchs_oddspapi.csv"


def noter_matchs(sport: str, matchs: dict) -> int:
    """24 déc. : note le numéro OddsPapi de chaque match vu dans une lecture déjà faite (aucune requête de plus). Sert à comparer
    chaque pari à la dernière cote de Pinnacle (cloture.py). Un match déplacé est remis à jour. Ne fait jamais planter la lecture."""
    try:
        import memoire
        import pandas as pd
        cols = ["sport", "fixture", "dom", "vis", "debut"]
        vus = {str(i): [sport, str(i), x[1], x[2], x[3]] for i, x in (matchs or {}).items() if x and x[1] and x[2] and x[3]}
        if not vus:
            return 0
        df, sha = memoire.lire(FICHIER_MATCHS)
        if df is None or df.empty or not set(cols) <= set(df.columns):
            if sha:                      # le fichier existe mais il est illisible : on n'écrase rien
                return 0
            df = pd.DataFrame(columns=cols)
        connus = dict(zip(df["fixture"].map(memoire.texte_id), df["debut"].astype(str)))
        neufs = {i: v for i, v in vus.items() if connus.get(i) != str(v[4])}
        if neufs:
            garde = df[~df["fixture"].map(memoire.texte_id).isin(set(neufs))]
            memoire.ecrire(FICHIER_MATCHS, pd.concat([garde, pd.DataFrame(list(neufs.values()), columns=cols)], ignore_index=True), sha)
        return len(neufs)
    except Exception as err:
        print(f"[oddspapi] matchs pas notés : {type(err).__name__}", flush=True)
        return 0


def _matchs_notes(sport: str, evts: list) -> dict | None:
    """24 déc. : les matchs déjà notés sur la branche « donnees » (noter_matchs), si TOUS les matchs reçus y sont, avec la même heure.
    Épargne environ une requête par sport et par jour. Un seul match inconnu ou déplacé : None, on redemande la liste."""
    try:
        import memoire
        df, _ = memoire.lire(FICHIER_MATCHS)
        if df is None or df.empty or not {"sport", "fixture", "dom", "vis", "debut"} <= set(df.columns):
            return None
        df = df[df["sport"] == sport]
        notes = {memoire.texte_id(f): (f"{v} @ {d}", d, v, h) for f, d, v, h in zip(df["fixture"], df["dom"], df["vis"], df["debut"])}
        meme = lambda a, b: _dt.fromisoformat(str(a).replace("Z", "+00:00")) == _dt.fromisoformat(str(b).replace("Z", "+00:00"))
        for ev in evts:
            n, h = notes.get(str(ev.get("fixtureId"))), ev.get("startTime")
            if n is None or not h or not meme(h, n[3]):
                return None
        return notes if evts else None
    except Exception as err:
        print(f"[oddspapi] matchs notés pas lus : {type(err).__name__}", flush=True)
        return None


@st.cache_data(ttl=14 * 3600, show_spinner=False)
def _gagnants(cle: str, sport: str, periode: str, site: str = "bet365") -> list[dict]:
    """Tous les marchés bet365 de tous les matchs à venir de la ligue (UNE requête).
    [{debut: heure du match, noms: (domicile, visiteur), prix: {équipe: décimale}, lignes: [marché, période, ligne, issue, joueur, prix, principale]}]"""
    # 22 déc. : « periode » SANS tiret bas au début. Streamlit ignore les paramètres qui commencent par « _ » : la
    # lecture du soir redonnait celle de l'après-midi. L'heure est gardée dans la réponse : le cache garde donc l'heure
    # de la VRAIE lecture.
    sport_id, mot = SPORTS[sport]
    ligue, _ = _ligue(cle, sport_id, mot)
    marches = _marches(cle)
    # Noté juste AVANT l'appel réseau : l'âge peut être surestimé de quelques secondes, jamais sous-estimé.
    lu_le = _dt.now(_ZI("America/Toronto")).isoformat(timespec="seconds")
    data = _get("odds-by-tournaments", cle, tournamentIds=ligue, bookmakers=site)
    evts = data if isinstance(data, list) else data.get("data", [data])
    noter_numeros(sport, evts)
    matchs = _matchs_notes(sport, evts)
    if matchs is None:
        matchs = _matchs(cle, ligue)
        noter_matchs(sport, matchs)
    out = []
    for ev in evts:
        info_m = matchs.get(str(ev.get("fixtureId")))
        if not info_m:
            continue
        n1, n2 = info_m[1], info_m[2]          # participant1 = domicile, participant2 = visiteur
        try:   # jour du match, heure de l'Est (la liste contient aussi les matchs des prochains jours)
            jour = _dt.fromisoformat(str(info_m[3]).replace("Z", "+00:00")).astimezone(_ZI("America/Toronto")).date().isoformat()
        except (ValueError, TypeError):
            jour = ""
        prix, lignes = {}, []
        for _, b in (ev.get("bookmakerOdds") or {}).items():
            if b.get("suspended") is True:
                continue
            for mid, mk in (b.get("markets") or {}).items():
                if mk.get("marketActive") is False:      # 22 déc. : marché fermé chez bet365, vieux prix
                    continue
                info = marches.get(int(mid), {})
                type_ = str(info.get("marketType", ""))
                periode = str(info.get("period", ""))
                noms_issues = {int(o["outcomeId"]): str(o.get("outcomeName")) for o in info.get("outcomes", [])}
                for oid, oc in (mk.get("outcomes") or {}).items():
                    try:
                        issue = noms_issues.get(int(oid), str(oid))
                    except ValueError:
                        issue = str(oid)
                    for _, pl in (oc.get("players") or {}).items():
                        if not pl.get("price") or pl.get("active") is False:   # prix retiré : on ne s'en sert pas
                            continue
                        # « 3.5/over » : la ligne et le côté sont aussi dans l'étiquette du site
                        etiq = str(pl.get("bookmakerOutcomeId") or "").lower()
                        if issue not in ("Over", "Under", "Yes", "No") and ("over" in etiq or "under" in etiq):
                            issue = "Over" if "over" in etiq else "Under"
                        lignes.append({"type": type_, "periode": periode, "ligne": info.get("handicap"),
                                       "prop": bool(info.get("playerProp")), "issue": issue,
                                       "joueur": pl.get("playerName"), "prix": float(pl["price"]),
                                       "principale": bool(pl.get("mainLine"))})
                        if type_ == "moneyline" and not info.get("playerProp") and periode in ("result", "fulltime", ""):
                            if issue in ("1", "Home"):
                                prix[n1] = float(pl["price"])
                            elif issue in ("2", "Away"):
                                prix[n2] = float(pl["price"])
        out.append({"noms": (n1, n2), "prix": prix, "lignes": lignes, "jour": jour, "lu_le": lu_le,
                    "debut": info_m[3]})
    print(f"[oddspapi] {sport} : {len(out)} matchs, {sum(len(e['lignes']) for e in out)} cotes {site}", flush=True)
    return out


_ECHECS: dict = {}   # (sport, jour) -> True : une erreur aujourd'hui = on ne réessaie pas avant demain


def lu_le(lst: list[dict]) -> str | None:
    """Heure de la vraie lecture OddsPapi (pas celle où le cache a répondu)."""
    return next((ev["lu_le"] for ev in lst or [] if ev.get("lu_le")), None)


def age_min(lst: list[dict], maintenant=None) -> float | None:
    """Âge de la lecture en minutes. None = heure inconnue (à traiter comme trop vieille)."""
    try:
        maintenant = maintenant or _dt.now(_ZI("America/Toronto"))
        return (maintenant - _dt.fromisoformat(lu_le(lst))).total_seconds() / 60
    except (TypeError, ValueError):
        return None


POIDS_PINNACLE = 0.7    # probabilité du marché = 70 % Pinnacle (le site le plus précis) + 30 % moyenne des sites


HEURE_2E_LECTURE = 18   # 21 déc. : 2e lecture bet365 à partir de 18 h, pour les passages d'avant-match (19 h et +)


def periode_lecture(maintenant, site: str = "bet365") -> str:
    """Clé de la lecture en mémoire : bet365 = 2 lectures par jour (+ 1 si un match commence à 15 h 10 ou avant : lecture_du_matin) (midi-18 h, puis 18 h et +) pour que le prix des
    paris d'avant-match soit frais. Pinnacle = 1 seule par jour (il sert à la probabilité, pas au prix)."""
    jour = str(maintenant.date())
    if site != "bet365":
        return jour
    return f"{jour}-soir" if maintenant.hour >= HEURE_2E_LECTURE else f"{jour}-aprem"


# 25 déc. : NBA et LNH. Le bot mise au moins 1 h avant le match, donc un match de 15 h 10 ou avant n'a rien à la lecture de 14 h, et celle de
# 11 h 30 était trop tard pour midi (SA @ NY, Noël). Une lecture de 85 à 60 min avant le PREMIER match sert à tous les matchs de l'après-midi.
MATIN_FIN = (15, 10)
MATIN_MIN = 85
MATIN_AVANT = 14          # à partir de 14 h : la lecture de l'après-midi, comme avant (pour les matchs du soir)
NFL_TOT_MIN, NFL_TOT_HEURE = 85, 15    # 24 déc. : NFL, premier match avant 15 h = lecture de 85 à 60 min avant (l'avantage est là 1 h avant)


def lecture_du_matin(maintenant, prochain, sport: str = "NBA") -> bool:
    """23 et 25 déc. (accord de Jérémy) : avant 14 h, une lecture de plus, SEULEMENT si un match commence bientôt et qu'il serait
    trop tard pour miser dessus à la lecture de 14 h (ex. NBA de Noël à midi, LNH du samedi à 13 h).
    24 déc., NFL : la lecture du premier match de la journée (13 h le dimanche) se fait environ une heure avant, et elle sert jusqu'au
    début de ce match. Celle de l'après-midi vient ensuite, vers 14 h, pour les matchs plus tardifs."""
    try:
        attente = (prochain - maintenant).total_seconds() / 60
        p = prochain.astimezone(maintenant.tzinfo)
    except (AttributeError, TypeError, ValueError):
        return False
    if sport == "NFL":
        return p.hour < NFL_TOT_HEURE and 0 < attente <= NFL_TOT_MIN
    return maintenant.hour < MATIN_AVANT and 0 < attente <= MATIN_MIN and (p.hour, p.minute) <= MATIN_FIN


def _matchs_du_matin(lst: list[dict], maintenant) -> list[dict]:
    """Seulement les matchs qui commencent à 15 h 10 ou avant : les autres attendent la lecture de l'après-midi."""
    out = []
    for ev in lst or []:
        try:
            d = _dt.fromisoformat(str(ev.get("debut")).replace("Z", "+00:00")).astimezone(maintenant.tzinfo)
        except (ValueError, TypeError):
            continue
        if d.date() == maintenant.date() and (d.hour, d.minute) <= MATIN_FIN:
            out.append(ev)
    return out


def gagnants(cle: str | None, sport: str, site: str = "bet365", prochain=None) -> list[dict]:
    """Cotes bet365 du jour (2 lectures par jour et par sport : après-midi et soir). Liste vide si pas de clé, erreur ou forfait épuisé.
    19 déc. : une erreur n'était pas gardée en mémoire, donc chaque clic dans l'app redemandait → forfait vidé."""
    if not cle or sport not in SPORTS:
        return []
    try:   # 20 déc. : seul le robot dépense les requêtes (pas Jérémy ni Gab quand ils ouvrent l'app)
        import parallele
        if parallele.lecture_seule():
            return []
    except Exception:
        pass
    maintenant = _dt.now(_ZI("America/Toronto"))
    matin = lecture_du_matin(maintenant, prochain, sport)
    if maintenant.hour < 12 and not matin:
        return []          # pas de lecture avant midi (cotes plus stables), sauf pour un match de midi ou avant
    _recaler(cle)
    # 24 déc. : Pinnacle décide des props dans les trois sports, sa lecture passe donc aussi longtemps que celle de bet365
    if utilisees_ce_mois() >= LIMITE_MOIS - reserve():
        return []
    # NBA et LNH : une seule lecture tôt par jour (la clé ne dépend pas du match) ; NFL : inchangé
    periode = f"{maintenant.date()}-matin{f'{prochain:%H%M}' if sport == 'NFL' else ''}" if matin else periode_lecture(maintenant, site)
    if _ECHECS.get((sport, periode, site)):
        return []
    try:
        lst = _gagnants(cle, sport, periode, site)
        return _matchs_du_matin(lst, maintenant) if matin and sport != "NFL" else lst
    except Exception as err:
        _ECHECS[(sport, periode, site)] = True
        print(f"[oddspapi] {sport} {site} : {err} (on ne réessaie pas avant la prochaine lecture)", flush=True)
        return []


def _sans_marge(a: int | None, b: int | None) -> float | None:
    """Probabilité du côté « a », marge du site enlevée. None s'il manque un côté."""
    if a is None or b is None:
        return None
    pa, pb = (100 / (a + 100) if a > 0 else -a / (-a + 100)), (100 / (b + 100) if b > 0 else -b / (-b + 100))
    return pa / (pa + pb) if pa + pb > 0 else None


def proba_pinnacle(lst: list[dict], marche: str, nom_dom: str, nom_vis: str, cote_choisie: bool,
                   ligne: float | None = None) -> float | None:
    """Probabilité « vraie » selon Pinnacle (marge enlevée) pour le gagnant (h2h) ou un total. None si absent.
    h2h : cote_choisie = True pour l'équipe à domicile. totals : True pour « plus de »."""
    if not lst:
        return None
    if marche == "h2h":
        a, b = cote_bet365(lst, nom_dom, nom_vis), cote_bet365(lst, nom_vis, nom_dom)
    elif marche == "totals" and ligne is not None:
        a, b = cote_total(lst, nom_dom, nom_vis, True, ligne), cote_total(lst, nom_dom, nom_vis, False, ligne)
    else:
        return None
    p = _sans_marge(a, b)
    if p is None:
        return None
    return p if cote_choisie else 1 - p


def avec_pinnacle(p_marche: float, p_pin: float | None) -> float:
    """Mélange la probabilité du marché (moyenne des sites) avec celle de Pinnacle, si on l'a."""
    if p_pin is None or not 0.01 < p_pin < 0.99:
        return p_marche
    return POIDS_PINNACLE * p_pin + (1 - POIDS_PINNACLE) * p_marche


def cote_bet365(lst: list[dict], nom_choisi: str, nom_autre: str, jour: str | None = None) -> int | None:
    """Cote américaine bet365 pour « nom_choisi gagne », ou None. On relie par le dernier mot du nom
    (« Canadiens », « Lightning », « Eagles ») et par la date du match."""
    if not lst or not nom_choisi:
        return None
    ev = _match(lst, nom_choisi, nom_autre, jour)
    if not ev:
        return None
    mot = lambda s: (_n(s).split() or [""])[-1]
    for nom_api, d in ev["prix"].items():
        if mot(nom_api) == mot(nom_choisi):
            return _us(d)
    return None


def _us(d: float) -> int | None:
    if not d or d <= 1:
        return None
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def _aujourdhui() -> str:
    return _dt.now(_ZI("America/Toronto")).date().isoformat()


def _match(lst: list[dict], nom_a: str, nom_b: str, jour: str | None = None) -> dict | None:
    """Le match de CE jour-là (deux équipes peuvent se revoir deux jours plus tard)."""
    mot = lambda s: (_n(s).split() or [""])[-1]
    a, b = mot(nom_a), mot(nom_b)
    jour = jour or _aujourdhui()
    for ev in lst:
        m = {mot(x) for x in ev["noms"]}
        if a in m and (not b or b in m) and (not ev.get("jour") or ev["jour"] == jour):
            return ev
    return None


def cote_total(lst: list[dict], nom_dom: str, nom_vis: str, plus: bool, ligne: float,
               jour: str | None = None) -> int | None:
    """Cote bet365 « plus/moins de X » (total du match complet). None si bet365 n'a pas cette ligne exacte."""
    ev = _match(lst, nom_dom, nom_vis, jour)
    if not ev:
        return None
    for l in ev["lignes"]:
        if l["type"] == "totals" and not l["prop"] and l["periode"] in ("result", "fulltime", "") \
                and l["ligne"] is not None and abs(float(l["ligne"]) - float(ligne)) < 1e-6 \
                and l["issue"] == ("Over" if plus else "Under"):
            return _us(l["prix"])
    return None


# Écarts (puck line, écart NBA/NFL). Vérifié le 21 déc. sur la page de test (LNH, NBA, NFL) : chez OddsPapi,
# « handicap » est celui de l'équipe à DOMICILE, le même pour les deux côtés (ex. DAL −1,5 à 2,05 et CGY +1,5 à 1,72
# sont tous les deux « handicap −1,5 »).
ECARTS_BET365 = True
_TYPES_ECART = ("spreads", "spread", "handicap", "asianhandicap", "pointspread", "puckline", "runline")


def _est_ecart(l: dict) -> bool:
    t = str(l.get("type", "")).lower().replace("_", "").replace("-", "").replace(" ", "")
    return t in _TYPES_ECART and not l.get("prop") and l.get("periode") in ("result", "fulltime", "")


def cote_ecart(lst: list[dict], nom_dom: str, nom_vis: str, dom_choisi: bool, point: float,
               jour: str | None = None) -> int | None:
    """Cote bet365 d'un écart. point = l'écart de l'équipe choisie (ex. −1,5 pour le favori à domicile).
    Garde-fous : les deux côtés doivent exister au même handicap, et former un vrai marché à deux issues
    (somme des probabilités entre 1,00 et 1,12). Sinon : None (la cote reste « estimée », le bot ne mise pas)."""
    if not ECARTS_BET365:
        return None
    ev = _match(lst, nom_dom, nom_vis, jour)
    if not ev:
        return None
    mot = lambda s: (_n(s).split() or [""])[-1]
    if mot(ev["noms"][0]) != mot(nom_dom):      # le domicile d'OddsPapi doit être le même que le nôtre
        return None
    h_dom = float(point) if dom_choisi else -float(point)
    voulu, autre = (("1", "Home"), ("2", "Away")) if dom_choisi else (("2", "Away"), ("1", "Home"))
    lignes = [l for l in ev["lignes"] if _est_ecart(l) and l["ligne"] is not None
              and abs(float(l["ligne"]) - h_dom) < 1e-6]
    a = [l for l in lignes if l["issue"] in voulu]
    b = [l for l in lignes if l["issue"] in autre]
    if len(a) != 1 or len(b) != 1:
        return None
    somme = 1 / a[0]["prix"] + 1 / b[0]["prix"]
    if not 1.0 <= somme <= 1.12:
        return None
    return _us(a[0]["prix"])


# nos marchés de props -> noms possibles chez OddsPapi (vus le 19 déc. : « players-blocks » avec « 1+, 3+, 5+ »)
_PROPS = {"player_points": ["points"], "player_rebounds": ["rebounds"], "player_assists": ["assists"],
          "player_threes": ["threes", "threepointers", "3pointers", "threepointersmade"],
          "player_receptions": ["receptions"], "player_anytime_td": ["td", "touchdowns", "anytimetd"],
          "player_pass_yds": ["passingyards", "passyards"], "player_rush_yds": ["rushingyards", "rushyards"],
          "player_reception_yds": ["receivingyards", "receptionyards"],
          "player_shots_on_goal": ["shots", "shotsongoal", "sog"], "shots_on_goal": ["shots", "shotsongoal", "sog"],
          "player_points_1plus": ["points"], "points_1plus": ["points"],
          "goalie_saves": ["saves", "goaliesaves"], "player_total_saves": ["saves", "goaliesaves"]}


MATCH_COMPLET = ("", "result", "fulltime", "fulltime+overtime")


@functools.lru_cache(maxsize=20_000)      # 23 déc. : 15 matchs NBA = des millions de comparaisons des mêmes noms
def _nom_normal(nom: str) -> list[str]:
    """« Stolarz, Anthony » -> [anthony, stolarz]."""
    nom = str(nom)
    if "," in nom:
        nom_f, _, prenom = nom.partition(",")
        nom = f"{prenom} {nom_f}"
    return _n(nom).split()


def _meme_joueur(a: str, b: str) -> bool:
    na, nb = _nom_normal(a), _nom_normal(b)
    if not na or not nb:
        return False
    return na == nb or (na[-1] == nb[-1] and na[0][:1] == nb[0][:1])


def cote_prop(lst: list[dict], nom_dom: str, nom_vis: str, joueur: str, marche: str, plus: bool,
              ligne: float | None, jour: str | None = None) -> int | None:
    """Cote bet365 d'une prop de joueur (même joueur, même stat, même ligne). None si introuvable.
    Deux formes chez OddsPapi : « playertotals-X » (plus/moins de 2.5) et « players-X » (« 3+ » = plus de 2.5)."""
    mots = _PROPS.get(str(marche))
    ev = _match(lst, nom_dom, nom_vis, jour)
    if not mots or not ev:
        return None
    types = {f"{debut}-{m}" for debut in ("players", "playertotals") for m in mots}
    for l in ev["lignes"]:
        if not l["prop"] or not l["joueur"]:
            continue
        t = l["type"].replace("_", "-").lower()
        # 23 déc. : la stat d'abord (rapide), le nom du joueur ensuite (lent)
        if t not in types or not _meme_joueur(l["joueur"], joueur):
            continue
        # 22 déc. : bet365 offre aussi des props d'un seul quart (« 10+ points » à 21,00). Match complet seulement.
        if str(l.get("periode") or "").lower() not in MATCH_COMPLET:
            continue
        issue = str(l["issue"]).strip()
        if any(t == f"players-{m}" for m in mots):
            if issue.endswith("+") and issue[:-1].isdigit():       # « 3+ » = plus de 2.5
                if plus and (ligne is None and issue == "1+" or ligne is not None
                             and abs(int(issue[:-1]) - 0.5 - float(ligne)) < 1e-6):
                    return _us(l["prix"])
            elif issue in ("Yes", "No") and (ligne is None or float(ligne) == 0.5):
                if issue == ("Yes" if plus else "No"):
                    return _us(l["prix"])
        if any(t == f"playertotals-{m}" for m in mots) and ligne is not None and l["ligne"] is not None \
                and abs(float(l["ligne"]) - float(ligne)) < 1e-6 and issue == ("Over" if plus else "Under"):
            return _us(l["prix"])
    return None
