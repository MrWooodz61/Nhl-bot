"""
Player props NBA : points, rebonds, passes, tirs de 3.

Stats des joueurs : feuilles de match ESPN (gratuit, non officiel), 10 derniers matchs de chaque équipe.
Cotes           : PropLine (basketball_nba), mêmes marchés que The Odds API.
Probabilité     : loi normale autour de la moyenne récente du joueur, mélangée avec le marché sans marge.
"""
from __future__ import annotations

import unicodedata
from math import erf, sqrt

import numpy as np
import pandas as pd
import streamlit as st

import parallele as parallele_

ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
PROPLINE = "https://api.prop-line.com/v1/sports/basketball_nba"
# marché PropLine -> (colonne ESPN, mot en français)
MARCHES = {
    "player_points": ("PTS", "points"),
    "player_rebounds": ("REB", "rebonds"),
    "player_assists": ("AST", "passes"),
    "player_threes": ("3PT", "tirs de 3"),
}
PAS_DE_VRAIES_COTES = ("prizepicks", "underdog", "sleeper", "dabble", "betr")   # sites fantasy, pas des books
NB_MATCHS = 10
MIN_MATCHS = 5
LIBELLE = "points, rebonds, passes, tirs de 3"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace(" jr", "").replace(" sr", "").replace(" iii", "").replace(" ii", "")
    return "".join(c for c in s if c.isalnum())


def phi(x: float) -> float:
    return 0.5 * (1 + erf(x / sqrt(2)))


def _nombre(v) -> float | None:
    s = str(v).strip()
    if not s or s in ("--", "-"):
        return None
    if "-" in s[1:]:          # « 3-7 » : réussis-tentés
        s = s.split("-")[0]
    try:
        return float(s)
    except ValueError:
        return None


def lire_boxscore(summary: dict) -> list[dict]:
    """Une ligne par joueur qui a joué : équipe, joueur, MIN, PTS, REB, AST, 3PT."""
    out = []
    for eq in summary.get("boxscore", {}).get("players", []):
        abbr = eq.get("team", {}).get("abbreviation")
        for bloc in eq.get("statistics", []):
            labels = [str(x).upper() for x in (bloc.get("labels") or bloc.get("names") or [])]
            if "PTS" not in labels:
                continue
            for a in bloc.get("athletes") or []:
                stats = a.get("stats") or []
                if len(stats) != len(labels) or a.get("didNotPlay"):
                    continue
                ligne = {"equipe": abbr, "joueur": a.get("athlete", {}).get("displayName", "")}
                for col in ("MIN", "PTS", "REB", "AST", "3PT"):
                    ligne[col] = _nombre(stats[labels.index(col)]) if col in labels else None
                if (ligne["MIN"] or 0) > 0:
                    out.append(ligne)
    return out


@st.cache_data(ttl=3 * 24 * 3600, show_spinner=False)
def boxscore(match_id: str, _get_json) -> list[dict]:
    return lire_boxscore(_get_json(f"{ESPN}/summary", {"event": match_id}) or {})


@st.cache_data(ttl=60 * 60, show_spinner="Stats des joueurs…")
def stats_joueurs(ids_ordonnes: list[str], _get_json, _en_parallele) -> pd.DataFrame:
    """ids_ordonnes : matchs terminés, du plus ancien au plus récent. Feuilles gardées dans GitHub."""
    import memoire
    ids = [memoire.texte_id(i) for i in ids_ordonnes]
    df = memoire.feuilles(ids, "cache_joueurs_nba.csv",
                          lambda mid: lire_boxscore(_get_json(f"{ESPN}/summary", {"event": mid}) or {}),
                          _en_parallele)
    if df.empty:
        return df
    ordre = {m: k for k, m in enumerate(ids)}
    df["ordre"] = df["match_id"].map(ordre)
    return df


@parallele_.en_arriere_plan(ttl=30 * 60, texte="Cotes des props NBA…")
def cotes_props(cle: str, matchs: tuple[tuple[str, str, str, str], ...], _get_json) -> pd.DataFrame:
    """Une ligne par (book, marché, joueur, ligne) avec la cote Plus et la cote Moins."""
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
                    joueur, prix, pt = o.get("description"), o.get("price"), o.get("point")
                    if not joueur or prix is None or pt is None:
                        continue
                    k = (f"{vis} @ {dom}", book, mk["key"], joueur, float(pt))
                    l = lignes.setdefault(k, {"match": k[0], "dom": dom, "vis": vis, "book": book, "marche": k[2],
                                              "joueur": joueur, "point": k[4], "plus": None, "moins": None})
                    cote_ = str(o.get("name", "")).lower()
                    if cote_ == "over":
                        l["plus"] = int(prix)
                    elif cote_ == "under":
                        l["moins"] = int(prix)
    return pd.DataFrame(list(lignes.values()))


def proba_plus(valeurs: list[float], ligne: float, marche: str = "") -> tuple[float, float]:
    """(probabilité de dépasser la ligne, moyenne). 3.1 : la loi dépend de la stat (voir distributions.py :
    binomiale négative pour tirs de 3 et rebonds ; normale pour le reste)."""
    import distributions
    v = np.array(valeurs, dtype=float)
    stat = MARCHES.get(marche, ("PTS", ""))[0]
    return distributions.proba_plus(v, ligne, stat), float(v.mean())


MATCHS_NOUVELLE_EQUIPE = 3     # règle de prudence (23 déc.), pas un seuil validé


def nouvelle_equipe(sj_joueur: pd.DataFrame, match: str) -> bool:
    """23 déc. (accord de Jérémy) : vrai si le joueur a moins de 3 matchs avec l'équipe pour laquelle il joue ce soir.
    Ses 10 derniers matchs viennent alors surtout d'une autre équipe (autre rôle, autres minutes) : pas de mise.
    Son équipe actuelle = celle de son dernier match ; si elle ne joue pas ce match, il vient tout juste d'arriver."""
    if sj_joueur is None or sj_joueur.empty or not {"equipe", "ordre"} <= set(sj_joueur.columns):
        return False
    h = sj_joueur.sort_values("ordre", kind="stable")
    actuelle = str(h["equipe"].iloc[-1])
    if actuelle not in str(match).split(" @ "):
        return True
    return int((h["equipe"].astype(str) == actuelle).sum()) < MATCHS_NOUVELLE_EQUIPE


def texte(joueur: str, marche: str, plus: bool, pt: float, mot: str) -> str:
    return f"{joueur} · {'plus de' if plus else 'moins de'} {pt:g} {mot}"
