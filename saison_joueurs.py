"""Stats de TOUTE la saison des joueurs, pour les props (en plus des 8-10 derniers matchs).

- NBA : Basketball-Reference (moyennes par match de la saison).
- NFL : nflverse (chaque match de la saison, gratuit, sur GitHub).

Les derniers matchs seuls, c'est peu : un gros match ou une blessure fausse la moyenne. Le bot mélange
maintenant la forme récente et la saison complète. Si un site ne répond pas, le bot fait comme avant.
"""
from datetime import date
import io

import numpy as np
import pandas as pd
import requests
import streamlit as st

from nba_props import norm

BBR = "https://www.basketball-reference.com/leagues/NBA_{annee}_per_game.html"
NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_{saison}.csv"
_ENTETE = {"User-Agent": "Mozilla/5.0 (compatible; nhl-bot)"}

# colonne du bot -> colonne de Basketball-Reference
_COL_NBA = {"PTS": "PTS", "REB": "TRB", "AST": "AST", "3PT": "3P"}
POIDS_SAISON_NBA = 0.5     # moyenne utilisée = moitié saison, moitié 10 derniers matchs
MIN_MATCHS_SAISON = 8


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def _nba(annee: int) -> dict:
    r = requests.get(BBR.format(annee=annee), timeout=25, headers=_ENTETE)
    if r.status_code != 200:
        raise RuntimeError(f"réponse {r.status_code}")
    r.encoding = "utf-8"            # sinon « Nurkić » devient « NurkiÄ‡ » et le joueur n'est pas trouvé
    t = pd.read_html(io.StringIO(r.text), attrs={"id": "per_game_stats"})[0]
    t = t[t["Player"].astype(str) != "Player"]          # lignes d'en-tête répétées
    out = {}
    for _, x in t.iterrows():                           # joueur échangé : 1re ligne = total des équipes
        k = norm(str(x["Player"]))
        if k in out or not k:
            continue
        try:
            g = float(x["G"])
        except (TypeError, ValueError):
            continue
        out[k] = {"G": g, **{c: pd.to_numeric(x[b], errors="coerce") for c, b in _COL_NBA.items()}}
    print(f"[basketball-reference] {len(out)} joueurs lus ({annee})", flush=True)
    return out


def nba(jour: date) -> dict:
    """{nom normalisé: {G, PTS, REB, AST, 3PT}} par match, saison en cours. Vide si le site ne répond pas."""
    try:
        return _nba(jour.year + 1 if jour.month >= 8 else jour.year)   # la saison 2026-27 s'appelle « 2027 »
    except Exception as err:
        print(f"[basketball-reference] inaccessible : {err}", flush=True)
        return {}


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def _nfl(saison: int) -> dict:
    r = requests.get(NFLVERSE.format(saison=saison), timeout=40, headers=_ENTETE)
    if r.status_code != 200:
        raise RuntimeError(f"réponse {r.status_code}")
    d = pd.read_csv(io.StringIO(r.text), low_memory=False,
                    usecols=["player_display_name", "week", "season_type", "passing_yards", "attempts",
                             "rushing_yards", "carries", "receiving_yards", "receptions", "targets",
                             "rushing_tds", "receiving_tds"])
    d = d[d["season_type"] == "REG"].sort_values("week")
    d["TD"] = d["rushing_tds"].fillna(0) + d["receiving_tds"].fillna(0)
    out = {}
    for nom, g in d.groupby("player_display_name"):
        a_joue = (g[["attempts", "carries", "targets"]].fillna(0).sum(axis=1) > 0)
        g = g[a_joue]
        if g.empty:
            continue
        out[norm(str(nom))] = {
            # passeur seulement s'il a lancé : sinon PASS_YDS vide (comme ESPN)
            "PASS_YDS": [float(v) for v, a in zip(g["passing_yards"].fillna(0), g["attempts"].fillna(0)) if a > 0],
            "RUSH_YDS": g["rushing_yards"].fillna(0).astype(float).tolist(),
            "REC_YDS": g["receiving_yards"].fillna(0).astype(float).tolist(),
            "REC": g["receptions"].fillna(0).astype(float).tolist(),
            "TD": g["TD"].astype(float).tolist(),
        }
    print(f"[nflverse] {len(out)} joueurs lus (saison {saison})", flush=True)
    return out


def nfl(jour: date) -> dict:
    """{nom normalisé: {stat: [valeur de chaque match de la saison]}}. Vide si le site ne répond pas."""
    try:
        return _nfl(jour.year if jour.month >= 8 else jour.year - 1)
    except Exception as err:
        print(f"[nflverse] inaccessible : {err}", flush=True)
        return {}


def valeurs(sp: str, saison_: dict, joueur: str, col: str, hist) -> list:
    """Les valeurs à utiliser pour le calcul : les derniers matchs + la saison complète.
    Si on n'a pas la saison du joueur, on garde les derniers matchs seulement (comme avant)."""
    hist = [float(v) for v in hist]
    s = saison_.get(norm(joueur)) if saison_ else None
    if not s or not hist:
        return hist
    if sp == "NFL":
        vals = s.get(col) or []
        if len(vals) < 4:
            return hist
        return hist + list(vals)            # les derniers matchs comptent deux fois (forme récente)
    # NBA : on décale les derniers matchs vers la moyenne de la saison (même écart-type)
    moy_s = s.get(col)
    if s.get("G", 0) < MIN_MATCHS_SAISON or moy_s is None or pd.isna(moy_s):
        return hist
    decalage = POIDS_SAISON_NBA * (float(moy_s) - float(np.mean(hist)))
    return [max(0.0, v + decalage) for v in hist]
