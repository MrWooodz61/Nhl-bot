"""Pinnacle comme juge des props NBA, NFL et LNH (24 déc., accord de Jérémy). Aucune requête de plus : on relit les réponses que le robot a
déjà reçues de bet365 et de Pinnacle.

Pourquoi (étude « max », branche etude-sources, 449 matchs, 20 oct. au 23 déc. 2026, cotes de 14 h, une prop par joueur) :
  bet365 paie au moins le juste prix de Pinnacle (même ligne) : 837 paris, +6,3 % [0 % ; +13 %], positif les trois mois ;
  l'avantage qui reste contre la fermeture de Pinnacle est d'environ 2 %. Même méthode 30 min avant le match : environ 0 %.
  Notre modèle (derniers matchs + saison) n'ajoute rien à Pinnacle : poids 0 % = meilleure prédiction que 15, 30 ou 50 %.

NFL (224 matchs, 9 sept. au 21 déc.) : même règle, 1 h avant le match ou vers 14 h : 353 paris, +17 % [+7 % ; +27 %], positif les quatre
  mois ; +14 % quand les résultats ne servent pas à reconnaître les joueurs ; environ +2 % contre la fermeture. La VEILLE : environ -1 %.
LNH (593 matchs) : avantage de 3 à 12 %, cote de 3,50 ou moins : 77 paris, 46 % passés, +23 % [-6 % ; +53 %] : pas prouvé en argent, donc
  les plafonds restent. Contre la fermeture : +4,3 % [+3,8 ; +4,8]. Poids du modèle : 0 % est le meilleur (19 677 props)."""
from __future__ import annotations

from math import exp, floor, lgamma, log

import pandas as pd

ECART_LECTURES_MIN = 30     # bet365 et Pinnacle doivent être lus en même temps (à 30 min près)
SPORTS_JUGES = ("NBA", "NFL")          # pages de equipes.py où Pinnacle décide des props misées (LNH : app.py, voir props_lnh)
STATS = {"player_points": "points", "player_rebounds": "rebounds", "player_assists": "assists", "player_threes": "3pointers"}
STATS_SPORT = {"NBA": STATS,
               "NFL": {"player_pass_yds": "passyards", "player_rush_yds": "rushyards", "player_reception_yds": "receivingyards",
                       "player_receptions": "receptions", "player_anytime_td": "td"},
               "LNH": {"points": "points", "assists": "assists", "goals": "goals", "shots_on_goal": "shotsongoal"}}
_TYPES = {sp: {f"playertotals-{v}": k for k, v in d.items()} for sp, d in STATS_SPORT.items()}
_TYPES_N = {sp: {f"players-{v}": k for k, v in d.items()} for sp, d in STATS_SPORT.items()}
_TYPES_N["LNH"]["players-anytimegoalscorer"] = "goals"
# dispersion de la binomiale négative, apprise sur octobre et novembre seulement
DISPERSION = {"player_points": 6.77, "player_rebounds": 24.52, "player_assists": 28.26, "player_threes": 15.75,
              "player_receptions": 13.2,                                                              # NFL
              "points": 400.0, "assists": 29.4, "goals": 11.6, "shots_on_goal": 39.0}                 # LNH (sept. à nov.)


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


DELAI_MAX_H = {"NFL": 7}     # NFL : pas la veille (testé : l'avantage n'est pas encore là), ni le matin pour un match du soir
HEURE_FIN = 18              # l'avantage est là à 14 h ; à 18 h 30 et 30 minutes avant le match, il a disparu
DELAI_MATCH_MIN = 60


def a_temps(debut, maintenant, sport: str = "NBA") -> bool:
    """Vrai si c'est le bon moment pour miser : avant 18 h, au moins une heure avant le match, et en NFL au plus 7 h avant."""
    reste = (debut - maintenant).total_seconds()
    return maintenant.hour < HEURE_FIN and DELAI_MATCH_MIN * 60 <= reste <= DELAI_MAX_H.get(sport, 48) * 3600


def _evenement(lst, m):
    import oddspapi
    return oddspapi._match(lst, m["nom_dom"], m["nom_vis"], m["debut"].date().isoformat()) if lst else None


def prix(lst, m, canon, sport: str = "NBA") -> dict:
    """{(marché, clé du joueur, ligne, plus): cote décimale} d'un site pour un match. Match complet seulement.
    « 5+ » = plus de 4,5. Même pari à deux prix différents (plus de 3 % d'écart) : douteux, on le laisse tomber.
    Une ligne plus facile qui paie plus qu'une ligne plus difficile est impossible : prix mal classé, on l'enlève aussi."""
    import oddspapi
    ev, vus = _evenement(lst, m), {}
    for l in (ev or {}).get("lignes", []):
        t, issue = str(l.get("type", "")).replace("_", "-").lower(), str(l.get("issue", "")).strip()
        if not l.get("prop") or not l.get("joueur") or str(l.get("periode") or "").lower() not in oddspapi.MATCH_COMPLET:
            continue
        types, types_n = _TYPES[sport], _TYPES_N[sport]
        if t in types and issue in ("Over", "Under") and l.get("ligne") is not None:
            cle = (types[t], canon(l["joueur"]), float(l["ligne"]), issue == "Over")
        elif t in types_n and issue.endswith("+") and issue[:-1].isdigit():
            cle = (types_n[t], canon(l["joueur"]), int(issue[:-1]) - 0.5, True)
        elif t in ("players-td", "players-anytimegoalscorer") and t in types_n and issue in ("Yes", "No"):     # marque : oui / non
            cle = (types_n[t], canon(l["joueur"]), 0.5, issue == "Yes")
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


def sans_marge(a: float, b: float, sport: str = "NBA") -> float:
    """Chances du côté « a » (cote décimale), marge du site enlevée. NBA : proportion (la méthode de l'étude). NFL et LNH : méthode
    « puissance », plus juste quand un côté est rare (buteur LNH : 27,7 % en proportion, 25,1 % en puissance, 25,8 % en vrai)."""
    x, y = 1 / a, 1 / b
    if sport == "NBA":
        return x / (x + y)
    lo, hi = 0.5, 4.0
    for _ in range(50):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if x ** k + y ** k > 1 else (lo, k)
    return x ** ((lo + hi) / 2)


def chances(pin, a_venir, canon, sport: str = "NBA") -> dict:
    """{(match, marché, clé du joueur, ligne): chances du « plus de »} selon Pinnacle, marge enlevée. Il faut les deux côtés."""
    out = {}
    if not pin or a_venir is None or a_venir.empty:
        return out
    for _, m in a_venir.iterrows():
        px = prix(pin, m, canon, sport)
        for (marche, joueur, ligne, plus), a in px.items():
            b = px.get((marche, joueur, ligne, False)) if plus else None
            if b and 1.0 <= 1 / a + 1 / b <= 1.2:
                out[(f"{m['vis']} @ {m['dom']}", marche, joueur, ligne)] = sans_marge(a, b, sport)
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


# NFL, verges : part des matchs où le joueur a dépassé 0,1 fois, 0,2 fois… 3 fois la ligne de Pinnacle (saison 2026, sept. à déc.).
# (petit rôle : ligne de 35 ou moins, gros rôle : plus de 35)
_VERGES = {
    "player_reception_yds": ([.818, .789, .763, .734, .703, .66, .627, .58, .542, .5, .471, .439, .412, .384, .357, .337, .316, .295, .273, .252,
                              .239, .224, .204, .193, .179, .167, .153, .146, .136, .123],
                             [.958, .931, .902, .867, .819, .742, .684, .622, .547, .486, .428, .38, .335, .289, .225, .198, .16, .127, .114, .083,
                              .069, .058, .046, .037, .031, .021, .017, .015, .015, .013]),
    "player_rush_yds": ([.896, .837, .791, .733, .671, .629, .566, .52, .476, .448, .41, .388, .373, .343, .317, .281, .267, .237, .223, .193,
                         .181, .169, .143, .135, .124, .104, .096, .08, .076, .068],
                        [.993, .967, .946, .915, .867, .804, .732, .641, .571, .471, .401, .344, .29, .227, .187, .146, .115, .083, .072, .057,
                         .044, .039, .028, .028, .022, .02, .017, .013, .013, .011]),
    "player_pass_yds": (None, [.986, .984, .981, .97, .956, .909, .86, .76, .664, .564, .415, .296, .186, .119, .079, .044, .019])}


def verges(marche: str, ligne: float, base: float, p_base: float) -> float | None:
    """Chances de dépasser une autre ligne de verges, à partir de la ligne de Pinnacle (base, p_base). None si trop loin."""
    petit, gros = _VERGES[marche]
    t = petit if base <= 35 else gros
    x = ligne / base * 10 if base > 0 else 0
    if t is None or not 1 <= x <= len(t):
        return None
    i = min(int(x), len(t) - 1)
    q = t[i - 1] + (x - i) * (t[i] - t[i - 1])
    lg = lambda p: log(p / (1 - p))
    return 1 / (1 + exp(-(lg(q) + lg(p_base) - lg(t[9]))))


def selon_echelle(marche: str, ligne: float, e: tuple) -> float | None:
    """Chances de dépasser « ligne » selon l'échelle du joueur (voir echelle)."""
    return verges(marche, ligne, e[1], e[0]) if marche in _VERGES else plus_de(ligne, e[0], DISPERSION[marche])


def echelle(ch: dict) -> dict:
    """{(match, marché, joueur): (moyenne, ligne de Pinnacle)} : à partir de sa ligne la plus proche de 50/50. Verges NFL : (chances, ligne)."""
    mieux = {}
    for (match, marche, joueur, ligne), p in ch.items():
        c = (match, marche, joueur)
        if (marche in DISPERSION or marche in _VERGES) and (c not in mieux or abs(p - 0.5) < abs(mieux[c][1] - 0.5)):
            mieux[c] = (ligne, p)
    return {c: (p if c[1] in _VERGES else moyenne_de(l, p, DISPERSION[c[1]]), l) for c, (l, p) in mieux.items()}


def selection_lnh(joueur: str, marche: str, plus: bool, ligne: float) -> str:
    """Le texte des props LNH du bot (« Nick Suzuki plus de 0.5 »). Buts et passes sont précisés, sinon « 1 but » et « 1 point » auraient
    exactement le même texte, et le bot les confondrait."""
    return f"{joueur} {'plus' if plus else 'moins'} de {ligne:g}" + {"goals": " buts", "assists": " passes"}.get(marche, "")


def props_lnh(b365, pin, a_venir, connus: dict, absents: set, norm, heures: dict, maintenant) -> list[dict]:
    """24 déc. : props LNH que Pinnacle et bet365 offrent à la même ligne, au format de app.py. Pinnacle seul donne les chances (poids du
    modèle : 0 %). Vide si les deux sites n'ont pas été lus ensemble ou si ce n'est pas le bon moment."""
    import oddspapi
    if a_venir is None or a_venir.empty or not lues_ensemble(b365, pin, maintenant):
        return []
    canon, out = nom_commun(connus, norm), []
    ch = chances(pin, a_venir, canon, "LNH")
    for _, m in a_venir.iterrows():
        match = f"{m['vis']} @ {m['dom']}"
        if not a_temps(m["debut"], maintenant):
            continue
        for (marche, k, ligne, plus), dec in prix(b365, m, canon, "LNH").items():
            p, cote = ch.get((match, marche, k, ligne)), oddspapi._us(dec)
            if p is None or k not in connus or k in absents or cote is None or not -300 <= cote <= 500:
                continue
            p = p if plus else 1 - p
            out.append({"Match": match, "Heure": heures.get(match, ""), "type": "prop", "Marché": marche,
                        "Sélection": selection_lnh(connus[k], marche, plus, ligne), "point": ligne, "joueur": connus[k], "Cote": cote, "Book": "bet365",
                        "p_marche": p, "p_bot": p, "marche_brut": "prop", "sel_brut": None, "Cote mon site": cote, "Edge": p * dec - 1, "Note": "",
                        "juge": "pinnacle", "p_ancien": None, "sans_marche": True, "lu_bet365": oddspapi.lu_le(b365)})
    return out
