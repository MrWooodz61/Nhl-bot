"""Logos des équipes (tous les sports) et rôle des joueurs NBA (titulaire ou banc, minutes) sur les cartes.

23 déc. (demande de Jérémy). AFFICHAGE SEULEMENT : rien ici ne change une chance, une cote, une mise ou un fichier.
- Logos : images publiques d'ESPN (NBA, NFL) et de la LNH, chargées par le téléphone. Une image absente ne montre rien.
- Équipe et rôle : lus dans les feuilles de match déjà gardées dans GitHub (aucune requête de plus à ESPN ou OddsPapi).
- Titulaire : ESPN écrit toujours les 5 partants en premier dans la feuille de match (vérifié le 23 déc. sur
  179 matchs, 3829 lignes : 100 %). C'est le rôle HABITUEL, pas l'alignement officiel du soir.
"""
from __future__ import annotations

import html
import re
import time
import unicodedata

import pandas as pd

LOGO_ESPN = "https://a.espncdn.com/combiner/i?img=/i/teamlogos/{ligue}/500-dark/{eq}.png&h=60&w=60"
LOGO_LNH = "https://assets.nhle.com/logos/nhl/svg/{eq}_dark.svg"
ICONES = {"🏀": "NBA", "🏈": "NFL", "🏒": "LNH"}          # UFC : pas d'équipes, donc pas de logo
CACHES = {"NBA": "cache_joueurs_nba.csv", "NFL": "cache_joueurs_nfl.csv", "LNH": "cache_an_lnh.csv"}
STATS = {"PTS", "REB", "AST", "3PT", "PASS_YDS", "RUSH_YDS", "REC_YDS", "REC", "TD"}
NB_MATCHS, MIN_MATCHS = 10, 3
_MEM: dict = {}                    # {sport: (heure, fiches)} : relu une fois par heure (5 min si la lecture a raté)


def sport_de(icone, r=None) -> str | None:
    """Le sport d'une carte : par l'icône de la page, sinon par la colonne « sport » (page Bilan)."""
    for texte in (icone, r.get("sport") if r is not None else None):
        for ic, sp in ICONES.items():
            if ic in str(texte or ""):
                return sp
    return None


def cle(nom) -> str:
    s = unicodedata.normalize("NFKD", str(nom or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[\s.]+(jr|sr|ii|iii|iv)\.?$", "", s.strip())
    return "".join(c for c in s if c.isalnum())


def equipes_de(match) -> list[str]:
    """« DAL @ SAC » -> ["DAL", "SAC"]. Autre chose (combat UFC, vide) -> []."""
    m = re.fullmatch(r"\s*([A-Z]{2,4}) @ ([A-Z]{2,4})\s*", str(match or ""))
    return list(m.groups()) if m else []


def logo(sport, eq, taille: float = 1.35) -> str:
    """L'image du logo en HTML, ou "" si on ne sait pas. alt vide : si l'image manque, rien ne s'affiche."""
    if sport not in CACHES or not re.fullmatch(r"[A-Z]{2,4}", str(eq or "")):
        return ""
    url = LOGO_LNH.format(eq=eq) if sport == "LNH" else LOGO_ESPN.format(ligue=sport.lower(), eq=eq.lower())
    return (f'<img src="{html.escape(url)}" alt="" style="height:{taille:g}em;width:auto;max-width:{taille * 1.5:g}em;'
            f'vertical-align:middle;display:inline-block;margin:0 .15em">')


def match_html(sport, match) -> str:
    """« DAL @ SAC » avec un logo de chaque côté."""
    eqs, txt = equipes_de(match), html.escape(str(match or ""))
    return f"{logo(sport, eqs[0])}{txt}{logo(sport, eqs[1])}" if eqs and sport else txt


def _role_nba(h: pd.DataFrame) -> dict:
    h = h.tail(NB_MATCHS)
    return {"n": len(h), "tit": int(h["tit"].sum()), "min": float(h["MIN"].mean()),
            "bas": float(h["MIN"].min()), "haut": float(h["MIN"].max())}


def calculer(sport: str, feuilles: pd.DataFrame, saison: pd.DataFrame | None = None) -> dict:
    """{clé du joueur: [{equipe, (NBA) n, tit, min, bas, haut}]}. Une entrée par équipe (homonymes)."""
    nom, mid = ("nom", "game") if sport == "LNH" else ("joueur", "match_id")
    if feuilles is None or feuilles.empty or not {nom, mid, "equipe"} <= set(feuilles.columns):
        return {}
    f = feuilles.dropna(subset=["equipe", nom]).copy()
    f["_id"] = pd.to_numeric(f[mid], errors="coerce")
    if sport == "NBA":
        f["tit"] = f.groupby(["_id", "equipe"]).cumcount() < 5       # avant tout tri : l'ordre d'ESPN compte
        f["MIN"] = pd.to_numeric(f["MIN"], errors="coerce")
    f["_t"] = f["_id"]
    if saison is not None and not saison.empty and {"id", "debut"} <= set(saison.columns):
        quand = dict(zip(pd.to_numeric(saison["id"], errors="coerce"), pd.to_datetime(saison["debut"], utc=True, errors="coerce")))
        t = f["_id"].map(quand)
        if t.notna().all():
            f["_t"] = t
    f["_cle"] = f[nom].map(cle)
    out: dict = {}
    for (k, eq), h in f.sort_values("_t", kind="stable").groupby(["_cle", "equipe"], sort=False):
        # NBA : les minutes comptent tous ses derniers matchs avec CETTE équipe
        # 24 déc. : ses 20 derniers matchs par stat, du plus ancien au plus récent (voir formes.py)
        vals = {} if sport == "LNH" else {c: pd.to_numeric(h[c], errors="coerce").tail(20).tolist() for c in h.columns if c in STATS}
        out.setdefault(k, []).append({"equipe": str(eq), "vals": vals, **(_role_nba(h) if sport == "NBA" else {})})
    return out


def _fiches(sport: str) -> dict:
    t, d = _MEM.get(sport, (0.0, None))
    if d is not None and time.time() - t < (3600 if d else 300):
        return d
    try:
        import memoire
        f, _ = memoire.lire(CACHES[sport])
        s = memoire.lire(f"cache_saison_{sport.lower()}.csv")[0] if sport in ("NBA", "NFL") else None
        d = calculer(sport, f, s)
    except Exception as err:           # l'affichage ne doit jamais faire planter la page
        print(f"[fiches] {sport} : {err}", flush=True)
        d = {}
    _MEM[sport] = (time.time(), d)
    return d


def nom_joueur(r) -> str:
    j = r.get("joueur")
    if j is not None and j == j and str(j).strip() and str(j) != "nan":
        return str(j)
    m = re.split(r" · | (?:plus|moins) de | (?:ne )?marque ", str(r.get("Sélection", r.get("selection", "")) or ""), maxsplit=1)
    return m[0] if len(m) == 2 and m[0] not in ("Plus", "Moins") else ""


def fiche(sport, r) -> dict | None:
    """La fiche du joueur de ce pari, seulement s'il joue pour une des deux équipes du match."""
    eqs = equipes_de(r.get("Match", r.get("match")))
    k = cle(nom_joueur(r))
    if sport not in CACHES or not eqs or not k:
        return None
    trouves = [x for x in _fiches(sport).get(k, []) if x["equipe"] in eqs]
    return trouves[0] if len(trouves) == 1 else None      # deux homonymes dans le même match : on ne devine pas


def logo_pari(sport, r) -> str:
    """Logo devant le pari : l'équipe du joueur (prop) ou l'équipe choisie (vainqueur, écart). Total : rien."""
    if not sport:
        return ""
    f = fiche(sport, r)
    if f:
        return logo(sport, f["equipe"], 1.15)
    eqs = equipes_de(r.get("Match", r.get("match")))
    mots = str(r.get("Sélection", r.get("selection", "")) or "").split()
    return logo(sport, mots[0], 1.15) if mots and mots[0] in eqs and not nom_joueur(r) else ""


def role_html(sport, r) -> str:
    """NBA : « 🪑 Banc · 21 min par match (12 à 28) · titulaire 2 de ses 10 derniers matchs »."""
    f = fiche(sport, r) if sport == "NBA" else None
    if not f or f["min"] != f["min"]:
        return ""
    n, t = f["n"], f["tit"]
    if n < MIN_MATCHS:                 # vient d'arriver : ses vieilles stats viennent d'une autre équipe
        if len(_fiches(sport).get(cle(nom_joueur(r)), [])) < 2:
            return ""
        role = "titulaire" if t == n else "banc" if t == 0 else "titulaire une fois sur deux"
        return (f'<div class="explic">🔀 Nouvelle équipe : {n} match{"s" if n > 1 else ""} avec {f["equipe"]} '
                f'({role}, {f["min"]:.0f} min par match)</div>')
    nom = "⭐ Titulaire" if t * 2 > n else "🔄 Titulaire une fois sur deux" if t * 2 == n else "🪑 Banc"
    txt = f"{nom} · {f['min']:.0f} min par match ({f['bas']:.0f} à {f['haut']:.0f})"
    if 0 < t < n and t * 2 != n:
        txt += f" · titulaire {t} de ses {n} derniers matchs"
    return f'<div class="explic">{txt}</div>'
