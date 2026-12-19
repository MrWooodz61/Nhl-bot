"""OddsPapi (oddspapi.io) : test des cotes bet365.

Plan gratuit = 250 requêtes PAR MOIS. Ce module ne fait rien tout seul : il est appelé seulement
quand tu appuies sur le bouton de test (4 requêtes la 1re fois, puis 1 par test grâce à la mémoire).
"""
import time

import requests
import streamlit as st

BASE = "https://api.oddspapi.io/v4"
SPORTS = {"LNH": (15, "nhl"), "NBA": (11, "nba"), "NFL": (14, "nfl")}
_COMPTE = {"utilisees": 0}


def _get(chemin: str, cle: str, **params):
    params["apiKey"] = cle
    for essai in range(2):
        r = requests.get(f"{BASE}/{chemin}", params=params, timeout=30)
        _COMPTE["utilisees"] += 1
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


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def _matchs(cle: str, ligue: int) -> dict:
    """{fixtureId: 'VIS @ DOM'} des matchs à venir. Gardé 3 h."""
    lst = _get("fixtures", cle, tournamentId=ligue, statusId=0)
    out = {}
    for f in lst:
        a = f.get("participant2Abbr") or f.get("participant2ShortName") or f.get("participant2Name")
        h = f.get("participant1Abbr") or f.get("participant1ShortName") or f.get("participant1Name")
        out[str(f["fixtureId"])] = (f"{a} @ {h}", f.get("participant1Name"), f.get("participant2Name"), f.get("startTime"))
    return out


def tester(cle: str, sport: str = "LNH", site: str = "bet365") -> tuple[list[dict], dict]:
    """Cotes « gagnant du match » de bet365 pour les matchs à venir + un petit résumé."""
    _COMPTE["utilisees"] = 0
    sport_id, mot = SPORTS[sport]
    ligue, nom_ligue = _ligue(cle, sport_id, mot)
    marches = _marches(cle)
    matchs = _matchs(cle, ligue)
    data = _get("odds-by-tournaments", cle, tournamentIds=ligue, bookmakers=site)
    evts = data if isinstance(data, list) else data.get("data", [data])
    lignes, sites_vus, n_props, n_marches = [], set(), 0, 0
    for ev in evts:
        bo = ev.get("bookmakerOdds") or {}
        sites_vus |= set(bo)
        nom = matchs.get(str(ev.get("fixtureId")), (str(ev.get("fixtureId")), "Équipe 1", "Équipe 2", ""))
        for slug, b in bo.items():
            for mid, mk in (b.get("markets") or {}).items():
                info = marches.get(int(mid), {})
                n_marches += 1
                if info.get("playerProp"):
                    n_props += 1
                    continue
                if info.get("marketType") != "moneyline" or str(info.get("period", "")) not in ("result", "fulltime", ""):
                    continue
                noms_issues = {int(o["outcomeId"]): o.get("outcomeName") for o in info.get("outcomes", [])}
                for oid, oc in (mk.get("outcomes") or {}).items():
                    for _, pl in (oc.get("players") or {}).items():
                        if pl.get("price"):
                            issue = noms_issues.get(int(oid), oid)
                            equipe = nom[1] if str(issue) in ("1", "Home") else nom[2] if str(issue) in ("2", "Away") else issue
                            lignes.append({"Match": nom[0], "Gagnant": equipe, f"Cote {site} (décimale)": pl["price"],
                                           "Américaine": pl.get("priceAmerican"), "Marché": info.get("marketName")})
    resume = {"ligue": nom_ligue, "matchs": len(evts), "sites": sorted(sites_vus), "marchés": n_marches,
              "props": n_props, "requêtes": _COMPTE["utilisees"]}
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


@st.cache_data(ttl=14 * 3600, show_spinner=False)
def _gagnants(cle: str, sport: str, _periode: str, site: str = "bet365") -> list[dict]:
    """[{noms: (nom1, nom2), prix: {nom: décimale}}] pour tous les matchs à venir de la ligue."""
    sport_id, mot = SPORTS[sport]
    ligue, _ = _ligue(cle, sport_id, mot)
    marches = _marches(cle)
    matchs = _matchs(cle, ligue)
    data = _get("odds-by-tournaments", cle, tournamentIds=ligue, bookmakers=site)
    evts = data if isinstance(data, list) else data.get("data", [data])
    out = []
    for ev in evts:
        info_m = matchs.get(str(ev.get("fixtureId")))
        if not info_m:
            continue
        n1, n2 = info_m[1], info_m[2]          # participant1 = domicile, participant2 = visiteur
        prix = {}
        for _, b in (ev.get("bookmakerOdds") or {}).items():
            for mid, mk in (b.get("markets") or {}).items():
                info = marches.get(int(mid), {})
                if info.get("playerProp") or info.get("marketType") != "moneyline" \
                        or str(info.get("period", "")) not in ("result", "fulltime", ""):
                    continue
                noms_issues = {int(o["outcomeId"]): str(o.get("outcomeName")) for o in info.get("outcomes", [])}
                for oid, oc in (mk.get("outcomes") or {}).items():
                    for _, pl in (oc.get("players") or {}).items():
                        if pl.get("price"):
                            iss = noms_issues.get(int(oid), str(oid))
                            if iss in ("1", "Home"):
                                prix[n1] = float(pl["price"])
                            elif iss in ("2", "Away"):
                                prix[n2] = float(pl["price"])
        if len(prix) == 2:
            out.append({"noms": (n1, n2), "prix": prix})
    print(f"[oddspapi] {sport} : {len(out)} matchs avec la cote bet365", flush=True)
    return out


def gagnants(cle: str | None, sport: str) -> list[dict]:
    """Cotes bet365 du jour (2 lectures par jour au plus). Liste vide si pas de clé ou erreur."""
    if not cle or sport not in SPORTS:
        return []
    maintenant = _dt.now(_ZI("America/Toronto"))
    if maintenant.hour < 12:
        return []          # une seule lecture par jour et par sport, à partir de midi (cotes plus stables)
    periode = str(maintenant.date())
    try:
        return _gagnants(cle, sport, periode)
    except Exception as err:
        print(f"[oddspapi] {sport} : {err}", flush=True)
        return []


def cote_bet365(lst: list[dict], nom_choisi: str, nom_autre: str) -> int | None:
    """Cote américaine bet365 pour « nom_choisi gagne », ou None. On relie par le dernier mot du nom
    (« Canadiens », « Lightning », « Eagles ») : les deux sites n'écrivent pas les noms pareil."""
    if not lst or not nom_choisi:
        return None
    mot = lambda s: (_n(s).split() or [""])[-1]
    a, b = mot(nom_choisi), mot(nom_autre)
    for ev in lst:
        n1, n2 = ev["noms"]
        m1, m2 = mot(n1), mot(n2)
        for nom_api, m in ((n1, m1), (n2, m2)):
            autre = m2 if nom_api == n1 else m1
            if m == a and (not b or autre == b):
                d = ev["prix"].get(nom_api)
                if d and d > 1:
                    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))
    return None
