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
