"""« 📊 Passé 7 de ses 10 derniers matchs · 12 de ses 20 derniers » sur les cartes de props (24 déc., demande de Jérémy).

AFFICHAGE SEULEMENT : rien ici ne change une chance, une cote ou une mise. Testé sur la saison (971 props où bet365 payait mieux que
Pinnacle) : « passé 6 fois sur 10 et plus » +7 %, « 4 fois sur 10 et moins » +8 %. La forme ne dit donc pas quels paris rapportent,
et c'est pour ça qu'il n'y a pas de couleur.
Seulement les matchs que le joueur a joués avec son équipe actuelle. NFL : les matchs où il a au moins une stat à l'attaque."""
from __future__ import annotations

import re
from datetime import date

import pandas as pd

import fiches

NB, COURT, MIN_AFFICHE = 20, 10, 5
COLONNES = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PT",
            "player_pass_yds": "PASS_YDS", "player_rush_yds": "RUSH_YDS", "player_reception_yds": "REC_YDS",
            "player_receptions": "REC", "player_anytime_td": "TD"}
LNH = {"points": lambda g: g.get("goals", 0) + g.get("assists", 0), "goals": lambda g: g.get("goals", 0),
       "assists": lambda g: g.get("assists", 0), "shots_on_goal": lambda g: g.get("shots", 0)}
LNH["points_1plus"] = LNH["points"]


def pari(r) -> tuple[str, float, bool] | None:
    """(stat, ligne, plus de ?) du pari, ou None si ce n'est pas une prop connue."""
    sel = str(r.get("Sélection", r.get("selection", "")) or "")
    m = re.search(r"\b(plus|moins) de (\d+(?:\.\d+)?)", sel)
    stat = next((str(x) for x in (r.get("stat"), r.get("Marché"), r.get("marche")) if str(x) in COLONNES or str(x) in LNH), None)
    if stat is None:
        return None
    if m:
        return stat, float(m.group(2)), m.group(1) == "plus"
    if stat == "player_anytime_td" and "marque" in sel:
        return stat, 0.5, "ne marque" not in sel
    return None


def _valeurs_lnh(r, stat: str) -> list[float]:
    """Les derniers matchs d'un joueur LNH, du plus ancien au plus récent (site de la LNH, gardé en mémoire)."""
    import nhl_props
    nhl, k = nhl_props.NHL(), fiches.cle(fiches.nom_joueur(r))
    trouves = {p["id"]: eq for eq in fiches.equipes_de(r.get("Match", r.get("match"))) for g in ("forwards", "defensemen")
               for p in (nhl.roster(eq) or {}).get(g, []) if fiches.cle(nhl_props.player_name(p)) == k}
    if len(trouves) != 1:
        return []
    pid, eq = next(iter(trouves.items()))
    logs = nhl.game_log(pid, nhl_props.season_id(date.today())) or []
    logs = sorted((g for g in logs if g.get("teamAbbrev", eq) == eq), key=lambda g: str(g.get("gameDate", "")))
    return [float(LNH[stat](g)) for g in logs]


def valeurs(sport, r, stat: str) -> list[float]:
    if sport == "LNH":
        return _valeurs_lnh(r, stat) if stat in LNH else []
    f = fiches.fiche(sport, r)
    return list((f or {}).get("vals", {}).get(COLONNES.get(stat), []))


def texte(sport, r) -> str:
    """La ligne à afficher, ou "" si on n'a pas assez de matchs."""
    try:
        p = pari(r)
        if p is None or sport not in ("NBA", "NFL", "LNH"):
            return ""
        stat, ligne, plus = p
        v = [x for x in valeurs(sport, r, stat) if x == x][-NB:]
        if len(v) < MIN_AFFICHE:
            return ""
        ok = [(x > ligne) if plus else (x < ligne) for x in v]
        court = ok[-COURT:]
        t = f"📊 Passé {sum(court)} de ses {len(court)} derniers matchs"
        return t + (f" · {sum(ok)} de ses {len(ok)} derniers" if len(ok) > COURT else "")
    except Exception as err:           # l'affichage ne doit jamais faire planter la page
        print(f"[formes] {sport} : {type(err).__name__}", flush=True)
        return ""


def html_(sport, r) -> str:
    t = texte(sport, r)
    return f'<div class="explic">{t}</div>' if t else ""


def completer(sport: str, eqs, saison: pd.DataFrame, nbp, get_json, en_parallele) -> None:
    """Passage du robot : garde aussi les feuilles de match plus vieilles (20 par équipe au lieu de 10), quelques-unes à la fois. ESPN, gratuit."""
    import memoire
    voulus = set()
    for e in eqs:
        voulus |= set(saison[(saison["dom"] == e) | (saison["vis"] == e)].tail(NB)["id"])
    ids = [i for i in saison["id"] if i in voulus]
    if ids:
        memoire.feuilles(ids, fiches.CACHES[sport], lambda mid: nbp.lire_boxscore(get_json(f"{nbp.ESPN}/summary", {"event": mid}) or {}),
                         en_parallele, max_nouvelles=24)
