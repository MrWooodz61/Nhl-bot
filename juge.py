"""Pinnacle comme juge des props NBA (24 déc., accord de Jérémy). Aucune requête de plus : on relit les réponses que le robot a
déjà reçues de bet365 et de Pinnacle.

Pourquoi (étude « max », branche etude-sources, 449 matchs, 20 oct. au 23 déc. 2026, cotes de 14 h, une prop par joueur) :
  bet365 paie au moins le juste prix de Pinnacle (même ligne) : 837 paris, +6,3 % [0 % ; +13 %], positif les trois mois ;
  l'avantage qui reste contre la fermeture de Pinnacle est d'environ 2 %. Même méthode 30 min avant le match : environ 0 %.
  Notre modèle (derniers matchs + saison) n'ajoute rien à Pinnacle : poids 0 % = meilleure prédiction que 15, 30 ou 50 %."""
from __future__ import annotations

from math import exp, floor, lgamma, log

import pandas as pd

ECART_LECTURES_MIN = 30     # bet365 et Pinnacle doivent être lus en même temps (à 30 min près)
STATS = {"player_points": "points", "player_rebounds": "rebounds", "player_assists": "assists", "player_threes": "3pointers"}
_TYPES = {f"playertotals-{v}": k for k, v in STATS.items()}
_TYPES_N = {f"players-{v}": k for k, v in STATS.items()}
# dispersion de la binomiale négative, apprise sur octobre et novembre seulement
DISPERSION = {"player_points": 6.77, "player_rebounds": 24.52, "player_assists": 28.26, "player_threes": 15.75}


def lisible(nom: str) -> str:
    """« Jones Jr., Derrick » -> « Derrick Jones Jr. »"""
    p = [x.strip() for x in str(nom or "").split(",")]
    return f"{p[1]} {p[0]}" if len(p) == 2 and all(p) else str(nom or "").strip()


def nom_commun(connus: dict, norm):
    """Renvoie une fonction nom -> clé commune (celle d'ESPN). Même nom, sinon même nom de famille et même initiale (« Nic » /
    « Nicolas ») si un seul joueur d'ESPN correspond. Inconnu : sa propre clé."""
    from oddspapi import _nom_normal

    def court(nom):
        x = [w for w in _nom_normal(lisible(nom)) if w not in ("jr", "sr", "ii", "iii", "iv")]
        return (x[-1], x[0][:1]) if x else None
    par_court: dict = {}
    for k, nom in connus.items():
        par_court.setdefault(court(nom), set()).add(k)
    memo: dict = {}

    def f(nom):
        if nom not in memo:
            k = norm(lisible(nom))
            autres = par_court.get(court(nom), set())
            memo[nom] = k if k in connus or len(autres) != 1 else next(iter(autres))
        return memo[nom]
    return f


def lues_ensemble(b365, pin, maintenant) -> bool:
    """Vrai si les deux sites ont été lus à 30 minutes près ET si la lecture bet365 est encore fraîche."""
    import oddspapi
    import ui
    if not b365 or not pin:
        return False
    age = oddspapi.age_min(b365, maintenant)
    try:
        ecart = abs((pd.Timestamp(oddspapi.lu_le(b365)) - pd.Timestamp(oddspapi.lu_le(pin))).total_seconds()) / 60
    except (TypeError, ValueError):
        return False
    return ecart <= ECART_LECTURES_MIN and age is not None and 0 <= age <= ui.AGE_MAX_BET365


HEURE_FIN = 18              # l'avantage est là à 14 h ; à 18 h 30 et 30 minutes avant le match, il a disparu
DELAI_MATCH_MIN = 60


def a_temps(debut, maintenant) -> bool:
    """Vrai si on est assez tôt pour miser : avant 18 h ET au moins une heure avant le match."""
    return maintenant.hour < HEURE_FIN and (debut - maintenant).total_seconds() >= DELAI_MATCH_MIN * 60


def _evenement(lst, m):
    import oddspapi
    return oddspapi._match(lst, m["nom_dom"], m["nom_vis"], m["debut"].date().isoformat()) if lst else None


def prix(lst, m, canon) -> dict:
    """{(marché, clé du joueur, ligne, plus): cote décimale} d'un site pour un match. Match complet seulement.
    « 5+ » = plus de 4,5. Même pari à deux prix différents (plus de 3 % d'écart) : douteux, on le laisse tomber.
    Une ligne plus facile qui paie plus qu'une ligne plus difficile est impossible : prix mal classé, on l'enlève aussi."""
    import oddspapi
    ev, vus = _evenement(lst, m), {}
    for l in (ev or {}).get("lignes", []):
        t, issue = str(l.get("type", "")).replace("_", "-").lower(), str(l.get("issue", "")).strip()
        if not l.get("prop") or not l.get("joueur") or str(l.get("periode") or "").lower() not in oddspapi.MATCH_COMPLET:
            continue
        if t in _TYPES and issue in ("Over", "Under") and l.get("ligne") is not None:
            cle = (_TYPES[t], canon(l["joueur"]), float(l["ligne"]), issue == "Over")
        elif t in _TYPES_N and issue.endswith("+") and issue[:-1].isdigit():
            cle = (_TYPES_N[t], canon(l["joueur"]), int(issue[:-1]) - 0.5, True)
        else:
            continue
        if float(l["prix"]) > 1:
            vus.setdefault(cle, []).append(float(l["prix"]))
    out = {k: min(v) for k, v in vus.items() if max(v) / min(v) <= 1.03}
    for (marche, joueur) in {(k[0], k[1]) for k in out}:
        mini = None
        for k in sorted((k for k in out if k[:2] == (marche, joueur) and k[3]), key=lambda k: -k[2]):
            if mini is not None and out[k] > mini * 1.005:
                del out[k]
            else:
                mini = out[k]
    return out


def chances(pin, a_venir, canon) -> dict:
    """{(match, marché, clé du joueur, ligne): chances du « plus de »} selon Pinnacle, marge enlevée. Il faut les deux côtés."""
    out = {}
    if not pin or a_venir is None or a_venir.empty:
        return out
    for _, m in a_venir.iterrows():
        px = prix(pin, m, canon)
        for (marche, joueur, ligne, plus), a in px.items():
            b = px.get((marche, joueur, ligne, False)) if plus else None
            if b and 1.0 <= 1 / a + 1 / b <= 1.2:
                out[(f"{m['vis']} @ {m['dom']}", marche, joueur, ligne)] = (1 / a) / (1 / a + 1 / b)
    return out


def plus_de(ligne: float, mu: float, k: float) -> float:
    """P(X > ligne), X ~ binomiale négative de moyenne mu et de dispersion k."""
    p, total = k / (k + mu), 0.0
    for x in range(int(floor(ligne)) + 1):
        total += exp(lgamma(x + k) - lgamma(k) - lgamma(x + 1) + k * log(p) + x * log(1 - p))
    return min(1.0, max(0.0, 1.0 - total))


def moyenne_de(ligne: float, p: float, k: float) -> float:
    """La moyenne qui donne exactement les chances de Pinnacle à sa ligne."""
    a, b = 0.01, 120.0
    for _ in range(45):
        m = (a + b) / 2
        a, b = (m, b) if plus_de(ligne, m, k) < p else (a, m)
    return (a + b) / 2


def echelle(ch: dict) -> dict:
    """{(match, marché, joueur): (moyenne, ligne de Pinnacle)} : à partir de sa ligne la plus proche de 50/50."""
    mieux = {}
    for (match, marche, joueur, ligne), p in ch.items():
        c = (match, marche, joueur)
        if marche in DISPERSION and (c not in mieux or abs(p - 0.5) < abs(mieux[c][1] - 0.5)):
            mieux[c] = (ligne, p)
    return {c: (moyenne_de(l, p, DISPERSION[c[1]]), l) for c, (l, p) in mieux.items()}
