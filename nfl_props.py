"""
Player props NFL : verges par la passe, par la course, sur réception, attrapés, touché marqué.

Stats des joueurs : feuilles de match ESPN (gratuit, non officiel), 8 derniers matchs de chaque équipe.
Cotes           : PropLine (football_nfl), mêmes marchés que The Odds API.
Probabilité     : loi normale autour de la moyenne récente (verges, attrapés), loi de Poisson (touchés),
                  mélangée avec le marché sans marge.
"""
from __future__ import annotations

from math import exp, sqrt

import numpy as np
import pandas as pd
import streamlit as st

import parallele as parallele_

from nba_props import PAS_DE_VRAIES_COTES, norm, phi, _nombre

ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
PROPLINE = "https://api.prop-line.com/v1/sports/football_nfl"
# marché PropLine -> (colonne, mot en français)
MARCHES = {
    "player_pass_yds": ("PASS_YDS", "verges par la passe"),
    "player_rush_yds": ("RUSH_YDS", "verges par la course"),
    "player_reception_yds": ("REC_YDS", "verges sur réception"),
    "player_receptions": ("REC", "attrapés"),
    "player_anytime_td": ("TD", "touché"),
}
NB_MATCHS = 8
MIN_MATCHS = 4
LIBELLE = "verges, attrapés, touchés"


def lire_boxscore(summary: dict) -> list[dict]:
    """Une ligne par joueur avec une stat : PASS_YDS, RUSH_YDS, REC_YDS, REC, TD (course + réception)."""
    joueurs: dict[tuple, dict] = {}
    for eq in summary.get("boxscore", {}).get("players", []):
        abbr = eq.get("team", {}).get("abbreviation")
        for bloc in eq.get("statistics", []):
            cat = str(bloc.get("name", "")).lower()
            if cat not in ("passing", "rushing", "receiving"):
                continue
            labels = [str(x).upper() for x in (bloc.get("labels") or [])]
            for a in bloc.get("athletes") or []:
                stats = a.get("stats") or []
                if len(stats) != len(labels):
                    continue
                nom = a.get("athlete", {}).get("displayName", "")
                j = joueurs.setdefault((abbr, nom), {"equipe": abbr, "joueur": nom, "PASS_YDS": None,
                                                     "RUSH_YDS": 0.0, "REC_YDS": 0.0, "REC": 0.0, "TD": 0.0})
                v = lambda lab: _nombre(stats[labels.index(lab)]) if lab in labels else None
                if cat == "passing":
                    j["PASS_YDS"] = v("YDS")
                elif cat == "rushing":
                    j["RUSH_YDS"] = v("YDS") or 0.0
                    j["TD"] += v("TD") or 0.0
                else:
                    j["REC_YDS"] = v("YDS") or 0.0
                    j["REC"] = v("REC") or 0.0
                    j["TD"] += v("TD") or 0.0
    return list(joueurs.values())


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def boxscore(match_id: str, _get_json) -> list[dict]:
    return lire_boxscore(_get_json(f"{ESPN}/summary", {"event": match_id}) or {})


@st.cache_data(ttl=60 * 60, show_spinner="Stats des joueurs…")
def stats_joueurs(ids_ordonnes: list[str], _get_json, _en_parallele) -> pd.DataFrame:
    """ids_ordonnes : matchs terminés, du plus ancien au plus récent. Feuilles gardées dans GitHub."""
    import memoire
    ids = [memoire.texte_id(i) for i in ids_ordonnes]
    df = memoire.feuilles(ids, "cache_joueurs_nfl.csv",
                          lambda mid: lire_boxscore(_get_json(f"{ESPN}/summary", {"event": mid}) or {}),
                          _en_parallele, max_nouvelles=24)   # feuilles NFL lourdes : 24 par chargement
    if df.empty:
        return df
    ordre = {m: k for k, m in enumerate(ids)}
    df["ordre"] = df["match_id"].map(ordre)
    return df


@parallele_.en_arriere_plan(ttl=60 * 60, texte="Cotes des props NFL…")
def cotes_props(cle: str, matchs: tuple[tuple[str, str, str, str], ...], _get_json) -> pd.DataFrame:
    evts = _get_json(f"{PROPLINE}/events", {"apiKey": cle}) or []
    import parallele
    _get_json = parallele.avance(_get_json, [
        (f"{PROPLINE}/events/{e['id']}/odds", {"apiKey": cle, "markets": ",".join(MARCHES), "oddsFormat": "american"})
        for e in [e for vis_, dom_, nv_, nd_ in matchs for e in evts if isinstance(e, dict)
                   and norm(e.get("home_team", "")) == norm(nd_) and norm(e.get("away_team", "")) == norm(nv_)]])
    lignes = {}
    for vis, dom, nom_vis, nom_dom in matchs:
        ev = next((e for e in evts if isinstance(e, dict) and norm(e.get("home_team", "")) == norm(nom_dom)
                   and norm(e.get("away_team", "")) == norm(nom_vis)), None)
        if not ev:
            continue
        data = _get_json(f"{PROPLINE}/events/{ev['id']}/odds",
                         {"apiKey": cle, "markets": ",".join(MARCHES), "oddsFormat": "american"}) or {}
        for bk in data.get("bookmakers", []):
            book = bk.get("key", "?")
            if any(x in book.lower() for x in PAS_DE_VRAIES_COTES):
                continue
            for mk in bk.get("markets", []):
                if mk.get("key") not in MARCHES:
                    continue
                for o in mk.get("outcomes", []):
                    joueur, prix = o.get("description"), o.get("price")
                    cote_ = str(o.get("name", "")).lower()
                    pt = o.get("point")
                    if mk["key"] == "player_anytime_td":
                        # « marque un touché » = plus de 0.5. Certains sites mettent aussi « 2 touchés ou plus »
                        # (plus de 1.5) sous le même marché : avant le 19 déc., sa cote (+2213…) écrasait la vraie.
                        if pt is not None and abs(float(pt) - 0.5) > 1e-6:
                            continue
                        pt = 0.5
                    if not joueur or prix is None or pt is None:
                        continue
                    k = (f"{vis} @ {dom}", book, mk["key"], joueur, float(pt))
                    l = lignes.setdefault(k, {"match": k[0], "dom": dom, "vis": vis, "book": book, "marche": k[2],
                                              "joueur": joueur, "point": k[4], "plus": None, "moins": None})
                    if cote_ in ("over", "yes"):
                        l["plus"] = int(prix)
                    elif cote_ in ("under", "no"):
                        l["moins"] = int(prix)
    return pd.DataFrame(list(lignes.values()))


def proba_plus(valeurs: list[float], ligne: float, marche: str = "") -> tuple[float, float]:
    v = np.array(valeurs, dtype=float)
    mu = float(v.mean())
    if marche == "player_anytime_td":
        lam = (v.sum() + 0.35 * 2) / (len(v) + 2)       # tiré un peu vers 0.35 touché/match
        return 1 - exp(-lam), mu
    # 3.1 : la loi dépend de la stat (voir distributions.py : binomiale négative pour les attrapés,
    # gamma pour les verges sur réception, normale pour les verges au sol et à la passe)
    import distributions
    stat = MARCHES.get(marche, ("REC_YDS", ""))[0]
    return distributions.proba_plus(v, ligne, stat, plancher_rel=0.3), mu


def texte(joueur: str, marche: str, plus: bool, pt: float, mot: str) -> str:
    if marche == "player_anytime_td":
        return f"{joueur} · {'marque un touché' if plus else 'ne marque pas de touché'}"
    return f"{joueur} · {'plus de' if plus else 'moins de'} {pt:g} {mot}"
