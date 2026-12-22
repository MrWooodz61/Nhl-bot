"""an_lnh.py — Part du temps d'avantage numérique (AN) de chaque joueur LNH (22 déc.).

Testé sur la saison (etude-sources, 8 848 props « 1 point ou plus », du 15 nov. au 20 déc., entraîné seulement
sur les matchs d'avant) : ajouter la part d'AN des 5 derniers matchs rend la partie « historique du joueur »
nettement meilleure (log loss 0,6184 -> 0,6091). On ne l'utilise QUE pour « 1 point ou plus » (le seul testé).

Données : site gratuit de la LNH (play-by-play pour savoir quand il y a AN, shifts pour savoir qui est sur la
glace). Gardées dans cache_an_lnh.csv (GitHub) : chaque match n'est lu qu'une fois. Aucune requête OddsPapi.
"""
from __future__ import annotations

import math

import pandas as pd

FICHIER = "cache_an_lnh.csv"
COLONNES = ["game", "equipe", "nom", "pp", "pp_equipe"]
N_MATCHS = 5          # part d'AN = moyenne des 5 derniers matchs (avec des shifts) du joueur
MAX_NOUVEAUX = 40     # matchs lus au maximum par passage (le reste au passage suivant)
GARDE_MATCHS = 400    # matchs gardés dans le cache (environ 5 semaines de saison)
# Coefficients de la régression (étude du 21 déc., tous les matchs 2026-27 jusqu'au 20 déc.)
A, B, C = -0.9504, 0.2155, 1.7558
NHL = "https://api-web.nhle.com/v1"
SHIFTS = "https://api.nhle.com/stats/rest/en/shiftcharts?cayenneExp=gameId={gid}"


def norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum())


def _sec(t) -> int:
    if not t or ":" not in str(t):
        return 0
    m, s = str(t).split(":")[:2]
    return int(m) * 60 + int(s)


def intervalles_an(pbp: dict) -> dict[str, list[tuple[int, int]]]:
    """Moments (en secondes de match, périodes 1 à 3) où chaque équipe a plus de patineurs que l'autre."""
    dom, vis = pbp.get("homeTeam", {}).get("abbrev"), pbp.get("awayTeam", {}).get("abbrev")
    jeux = sorted(pbp.get("plays", []), key=lambda p: p.get("sortOrder", 0))
    av = {dom: [], vis: []}
    for a, b in zip(jeux, jeux[1:] + [None]):
        per = a.get("periodDescriptor", {}).get("number", 0)
        if not 1 <= per <= 3:
            continue
        t0 = (per - 1) * 1200 + _sec(a.get("timeInPeriod"))
        if b is not None and b.get("periodDescriptor", {}).get("number", 0) == per:
            t1 = (per - 1) * 1200 + _sec(b.get("timeInPeriod"))
        else:
            t1 = per * 1200
        c = str(a.get("situationCode") or "")
        if len(c) != 4 or t1 <= t0 or c[0] != "1" or c[3] != "1":   # filet désert : pas un vrai AN
            continue
        ga, gd = int(c[1]), int(c[2])
        if gd > ga:
            av[dom].append((t0, t1))
        elif ga > gd:
            av[vis].append((t0, t1))
    return av


def lignes_match(gid: int, pbp: dict, shifts: dict) -> list[dict]:
    """Temps d'AN de chaque joueur pour un match. Liste vide si les shifts manquent (ça arrive à la LNH)."""
    av = intervalles_an(pbp)
    pp, noms, eq = {}, {}, {}
    for s in (shifts or {}).get("data", []):
        if s.get("typeCode") != 517 or not 1 <= (s.get("period") or 0) <= 3:
            continue
        base = (s["period"] - 1) * 1200
        a, b = base + _sec(s.get("startTime")), base + _sec(s.get("endTime"))
        t = s.get("teamAbbrev")
        k = s.get("playerId")
        pp[k] = pp.get(k, 0) + sum(max(0, min(b, y) - max(a, x)) for x, y in av.get(t, []))
        noms[k], eq[k] = norm(f"{s.get('firstName', '')} {s.get('lastName', '')}"), t
    tot = {t: sum(y - x for x, y in v) for t, v in av.items()}
    lignes = [{"game": int(gid), "equipe": eq[k], "nom": noms[k], "pp": pp[k], "pp_equipe": tot.get(eq[k], 0)}
              for k in pp]
    # une équipe avec du temps d'AN mais personne dessus = shifts incomplets : on ne garde pas ce match
    somme = {}
    for l in lignes:
        somme[l["equipe"]] = somme.get(l["equipe"], 0) + l["pp"]
    return [l for l in lignes if not (l["pp_equipe"] > 0 and somme.get(l["equipe"], 0) == 0)]


def mettre_a_jour(cache: pd.DataFrame, saison: pd.DataFrame, equipes: set[str], get_json,
                  en_parallele=None) -> tuple[pd.DataFrame, bool]:
    """Lit les matchs récents des équipes du jour qui manquent dans le cache. Renvoie (cache, changé)."""
    if cache is None or cache.empty or not set(COLONNES) <= set(cache.columns):
        cache = pd.DataFrame(columns=COLONNES)
    lus = set(pd.to_numeric(cache["game"], errors="coerce").dropna().astype(int))
    voulus = []
    if saison is not None and not saison.empty:
        s = saison.sort_values("date")
        for e in equipes:
            ids = s[(s["dom"] == e) | (s["vis"] == e)]["id"].astype(int).tolist()[-10:]
            voulus += [i for i in ids if i not in lus]
    voulus = list(dict.fromkeys(sorted(voulus, reverse=True)))[:MAX_NOUVEAUX]
    if not voulus:
        return cache, False

    def lire(gid):
        return gid, get_json(f"{NHL}/gamecenter/{gid}/play-by-play"), get_json(SHIFTS.format(gid=gid))

    res = en_parallele(lire, voulus) if en_parallele else [lire(g) for g in voulus]
    nouv = []
    for gid, pbp, sh in res:
        if not pbp or sh is None:
            continue                      # erreur : on réessaiera
        l = lignes_match(gid, pbp, sh)
        # match sans shifts : une ligne vide pour ne pas le redemander à chaque passage
        nouv += l or [{"game": int(gid), "equipe": "", "nom": "", "pp": 0, "pp_equipe": 0}]
    if not nouv:
        return cache, False
    cache = pd.concat([cache, pd.DataFrame(nouv)], ignore_index=True)
    # on garde seulement les GARDE_MATCHS matchs les plus récents (le fichier reste petit, ~500 Ko)
    g = sorted(set(pd.to_numeric(cache["game"], errors="coerce").dropna().astype(int)))
    if len(g) > GARDE_MATCHS:
        cache = cache[pd.to_numeric(cache["game"], errors="coerce") >= g[-GARDE_MATCHS]]
    return cache.reset_index(drop=True), True


def parts(cache: pd.DataFrame, n: int = N_MATCHS) -> dict[str, float]:
    """Part d'AN (0 à 1) de chaque joueur : moyenne de ses n derniers matchs avec des données."""
    if cache is None or cache.empty or not set(COLONNES) <= set(cache.columns):
        return {}
    c = cache[(cache["nom"].astype(str) != "") & (pd.to_numeric(cache["pp_equipe"], errors="coerce") > 0)].copy()
    if c.empty:
        return {}
    c["part"] = c["pp"].astype(float) / c["pp_equipe"].astype(float)
    c["game"] = c["game"].astype(int)
    return {k: float(g.sort_values("game")["part"].tail(n).mean()) for k, g in c.groupby("nom")}


def p_corrigee(p_hist: float, part: float) -> float:
    """Historique du joueur corrigé avec sa part d'AN (régression de l'étude)."""
    p = min(0.97, max(0.03, float(p_hist)))
    z = A + B * math.log(p / (1 - p)) + C * min(1.0, max(0.0, float(part)))
    return 1 / (1 + math.exp(-z))
