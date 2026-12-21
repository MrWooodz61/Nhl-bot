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


# ---------------------------------------------------------------- matchs (pas juste les props)

NFLVERSE_EQUIPES = "https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_{saison}.csv"
_ABBR_ESPN = {"LA": "LAR", "WAS": "WSH"}   # nflverse -> ESPN
JEUX_PAR_MATCH = 55      # EPA par jeu -> points par match (environ 55 jeux utiles par équipe)
POIDS_EPA = 0.5          # force NFL = moitié résultats, moitié efficacité par jeu (EPA)


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def _nfl_epa(saison: int) -> dict:
    r = requests.get(NFLVERSE_EQUIPES.format(saison=saison), timeout=40, headers=_ENTETE)
    if r.status_code != 200:
        raise RuntimeError(f"réponse {r.status_code}")
    d = pd.read_csv(io.StringIO(r.text), low_memory=False)
    d = d[d["season_type"] == "REG"]
    d = d.assign(jeux=d["attempts"].fillna(0) + d["carries"].fillna(0) + d["sacks_suffered"].fillna(0),
                 epa=d["passing_epa"].fillna(0) + d["rushing_epa"].fillna(0))
    att = d.groupby("team")[["epa", "jeux"]].sum()
    dfn = d.groupby("opponent_team")[["epa", "jeux"]].sum()
    net = (att["epa"] / att["jeux"]) - (dfn["epa"] / dfn["jeux"])
    net = net - net.mean()
    out = {_ABBR_ESPN.get(e, e): float(v) for e, v in net.items() if pd.notna(v)}
    print(f"[nflverse] EPA de {len(out)} équipes (saison {saison})", flush=True)
    return out


def forces_nfl_epa(forces: dict, jour: date) -> dict:
    """Force NFL (points) : moitié écart de points réel, moitié efficacité par jeu (EPA, moins de chance)."""
    try:
        epa = _nfl_epa(jour.year if jour.month >= 8 else jour.year - 1)
    except Exception as err:
        print(f"[nflverse] EPA inaccessible : {err}", flush=True)
        return forces
    if len(epa) < 28:
        return forces
    return {e: (1 - POIDS_EPA) * f + POIDS_EPA * epa[e] * JEUX_PAR_MATCH if e in epa else f
            for e, f in forces.items()}


PART_POINTS_ABSENT = 0.15   # ancienne méthode (secours si la page « advanced » ne répond pas)
MAX_PENALITE_NBA = 12.0

# 3.1 : valeur d'un joueur = BPM (Box Plus/Minus, points par 100 possessions au-dessus de la moyenne) au-dessus
# du niveau « remplaçant » (-2,0, la définition de VORP de Basketball-Reference), × sa part des minutes (MP/48).
# Un match NBA ≈ 100 possessions, donc le résultat est en points d'écart par match.
BBR_AVANCE = "https://www.basketball-reference.com/leagues/NBA_{annee}_advanced.html"
NIVEAU_REMPLACANT = -2.0
# probabilité d'être absent selon le statut ESPN. EXPÉRIMENTAL (pas encore validé) : « out » est sûr ; « doubtful »
# joue rarement ; « questionable » joue plus souvent qu'il ne manque.
P_ABSENT = {"out": 1.0, "injured reserve": 1.0, "suspension": 1.0, "doubtful": 0.75, "questionable": 0.3,
            "day-to-day": 0.3}
MAX_PENALITE_NBA_BPM = 15.0


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def _nba_avance(annee: int) -> dict:
    r = requests.get(BBR_AVANCE.format(annee=annee), timeout=25, headers=_ENTETE)
    if r.status_code != 200:
        raise RuntimeError(f"réponse {r.status_code}")
    r.encoding = "utf-8"
    t = pd.read_html(io.StringIO(r.text), attrs={"id": "advanced"})[0]
    t = t[t["Player"].astype(str) != "Player"]
    out = {}
    for _, x in t.iterrows():
        k = norm(str(x["Player"]))
        if not k or k in out:
            continue
        g, mp, bpm = (pd.to_numeric(x.get(c), errors="coerce") for c in ("G", "MP", "BPM"))
        if pd.notna(g) and g > 0 and pd.notna(mp) and pd.notna(bpm):
            out[k] = {"G": float(g), "MPG": float(mp) / float(g), "BPM": float(bpm)}
    print(f"[basketball-reference] avancé : {len(out)} joueurs ({annee})", flush=True)
    return out


def nba_avance(jour: date) -> dict:
    try:
        return _nba_avance(jour.year + 1 if jour.month >= 8 else jour.year)
    except Exception as err:
        print(f"[basketball-reference] avancé inaccessible : {err}", flush=True)
        return {}


RYTHME_NBA = 99.0   # possessions par équipe par 48 min (ordre de grandeur de la ligue ; non mesuré par le bot)


def valeur_joueur_nba(a: dict) -> float:
    """Points d'écart par match qu'un joueur apporte au-dessus d'un remplaçant.
    Le BPM est en points par 100 POSSESSIONS : × (minutes / 48) × (possessions par match / 100).
    EXPÉRIMENTAL : pas validé (il faudrait des matchs avec/sans le joueur et les cotes du marché)."""
    return max(0.0, a["BPM"] - NIVEAU_REMPLACANT) * (a["MPG"] / 48.0) * (RYTHME_NBA / 100.0)


def penalite_nba_bpm(blesses: list[tuple[str, str]], avance: dict, matchs_equipe: int) -> tuple[float, list[str]]:
    """blesses = [(nom, statut ESPN)]. Pénalité (points) = Σ valeur × P(absent) × part des matchs joués.
    Un joueur absent depuis longtemps compte peu : la force de l'équipe tient déjà compte de son absence."""
    pen, notes = 0.0, []
    for nom, statut in blesses:
        p_abs = P_ABSENT.get(str(statut).lower().strip())
        a = avance.get(norm(nom)) if avance else None
        if not p_abs or not a or a["G"] < 3:
            continue
        p = valeur_joueur_nba(a) * p_abs * min(1.0, a["G"] / max(1, matchs_equipe))
        if p >= 0.3:
            pen += p
            notes.append(f"{nom} {statut} (-{p:.1f})")
    return min(pen, MAX_PENALITE_NBA_BPM), notes


def penalite_nba(absents: list[str], saison_: dict, matchs_equipe: int) -> tuple[float, list[str]]:
    """Pénalité (points) d'une équipe NBA selon TOUS ses joueurs absents, pondérée par leur importance.
    Un joueur absent depuis longtemps compte peu : sa force d'équipe tient déjà compte de son absence."""
    pen, notes = 0.0, []
    for nom in absents:
        s = saison_.get(norm(nom)) if saison_ else None
        if not s or pd.isna(s.get("PTS")) or s.get("G", 0) < 3:
            continue
        part_jouee = min(1.0, float(s["G"]) / max(1, matchs_equipe))
        p = PART_POINTS_ABSENT * float(s["PTS"]) * part_jouee
        if p >= 0.3:
            pen += p
            notes.append(f"{nom} absent (-{p:.1f})")
    return min(pen, MAX_PENALITE_NBA), notes
