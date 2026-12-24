"""Le test des pros (24 déc., demande de Jérémy) : chaque pari comparé à la DERNIÈRE cote de Pinnacle avant le match.

Tourne à part, une ou deux fois par matin (.github/workflows/cloture.yml), jamais pendant une analyse. Lit les bankrolls sur la branche
« donnees », demande les anciennes cotes à OddsPapi (« historical-odds » : gratuit, ne compte pas dans les 250), et écrit seulement
cloture_pinnacle.csv. Ne touche jamais aux bankrolls, aux picks ni aux mises. La clé vient des secrets et n'est jamais affichée.
Coût : 1 requête comptée par mois (la liste des marchés, gardée dans cache_marches_oddspapi.csv)."""
import csv
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

BASE = "https://api.oddspapi.io/v4"
ET = ZoneInfo("America/Toronto")
DEPART = "2026-12-21"
SPORTS = ("NBA", "LNH", "NFL")
F_CLO, F_MATCHS, F_NUM, F_MAR = "cloture_pinnacle.csv", "cache_matchs_oddspapi.csv", "cache_numeros_joueurs.csv", "cache_marches_oddspapi.csv"
C_CLO = ["sport", "date", "match", "selection", "p_pinnacle", "etat", "note_le"]
C_MAR = ["id", "type", "ligne", "issues", "lu_le"]
COMPLET = ("", "result", "fulltime", "fulltime+overtime")
JOURS_ESSAI = 5             # après 5 jours sans réponse, on n'essaie plus
MATCHS_MAX = 40             # par passage : environ 4 minutes
STATS = {"player_points": ("points",), "player_rebounds": ("rebounds",), "player_assists": ("assists",), "player_threes": ("3pointers", "threes"),
         "player_receptions": ("receptions",), "player_pass_yds": ("passingyards", "passyards"), "player_rush_yds": ("rushingyards", "rushyards"),
         "player_reception_yds": ("receivingyards", "receptionyards"), "points_1plus": ("points",), "points": ("points",),
         "shots_on_goal": ("shotsongoal", "shots"), "assists": ("assists",), "goals": ("goals",), "goalie_saves": ("saves",), "saves": ("saves",),
         "total_saves": ("saves",)}
_STATS_UTILES = {x for v in STATS.values() for x in v}
# dernier mot du nom de l'équipe -> abréviations utilisées dans les bankrolls (ESPN, LNH)
EQUIPES = {
    "NBA": {"hawks": "ATL", "nets": "BKN", "celtics": "BOS", "hornets": "CHA", "bulls": "CHI", "cavaliers": "CLE", "mavericks": "DAL", "nuggets": "DEN",
            "pistons": "DET", "warriors": "GS GSW", "rockets": "HOU", "pacers": "IND", "clippers": "LAC", "lakers": "LAL", "grizzlies": "MEM", "heat": "MIA",
            "bucks": "MIL", "timberwolves": "MIN", "pelicans": "NO NOP", "knicks": "NY NYK", "thunder": "OKC", "magic": "ORL", "76ers": "PHI", "suns": "PHX",
            "blazers": "POR", "kings": "SAC", "spurs": "SA SAS", "raptors": "TOR", "jazz": "UTAH UTA", "wizards": "WSH WAS"},
    "LNH": {"ducks": "ANA", "bruins": "BOS", "sabres": "BUF", "flames": "CGY", "hurricanes": "CAR", "blackhawks": "CHI", "avalanche": "COL", "jackets": "CBJ",
            "stars": "DAL", "wings": "DET", "oilers": "EDM", "panthers": "FLA", "kings": "LAK LA", "wild": "MIN", "canadiens": "MTL", "predators": "NSH",
            "devils": "NJD NJ", "islanders": "NYI", "rangers": "NYR", "senators": "OTT", "flyers": "PHI", "penguins": "PIT", "sharks": "SJS SJ",
            "kraken": "SEA", "blues": "STL", "lightning": "TBL TB", "leafs": "TOR", "mammoth": "UTA", "club": "UTA", "canucks": "VAN", "knights": "VGK",
            "capitals": "WSH", "jets": "WPG"},
    "NFL": {"cardinals": "ARI", "falcons": "ATL", "ravens": "BAL", "bills": "BUF", "panthers": "CAR", "bears": "CHI", "bengals": "CIN", "browns": "CLE",
            "cowboys": "DAL", "broncos": "DEN", "lions": "DET", "packers": "GB", "texans": "HOU", "colts": "IND", "jaguars": "JAX", "chiefs": "KC",
            "raiders": "LV", "chargers": "LAC", "rams": "LAR LA", "dolphins": "MIA", "vikings": "MIN", "patriots": "NE", "saints": "NO", "giants": "NYG",
            "jets": "NYJ", "eagles": "PHI", "steelers": "PIT", "49ers": "SF", "seahawks": "SEA", "buccaneers": "TB", "titans": "TEN", "commanders": "WSH WAS"}}


def mots(nom) -> list[str]:
    s = unicodedata.normalize("NFKD", str(nom or "")).encode("ascii", "ignore").decode().lower()
    if "," in s:
        a, _, b = s.partition(",")
        s = f"{b} {a}"
    s = re.sub(r"[^a-z0-9 ]", "", s.replace("-", " ").replace(".", " "))
    return [w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv")]


def abrevs(sport, nom) -> set:
    return set(EQUIPES[sport].get((mots(nom) or [""])[-1], "").split())


def heure(x) -> datetime:
    return datetime.fromisoformat(str(x).replace("Z", "+00:00"))


def lire_csv(dossier, f) -> list[dict]:
    p = os.path.join(dossier, f)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def ecrire_csv(dossier, f, cols, lignes) -> None:
    with open(os.path.join(dossier, f), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(lignes)


def demander(cle, chemin, **p):
    for essai in range(4):
        try:
            r = requests.get(f"{BASE}/{chemin}", params={**p, "apiKey": cle}, timeout=120)
        except requests.RequestException as err:            # jamais le texte de l'erreur : il contient l'adresse avec la clé
            print(chemin, type(err).__name__, flush=True)
            time.sleep(10)
            continue
        if r.status_code == 429 and chemin == "historical-odds":
            time.sleep(12)
            continue
        try:
            return r.status_code, r.json() if r.status_code == 200 else None
        except ValueError:
            time.sleep(5)
    return 0, None


def paris_a_noter(dossier, faits: set, aujourdhui: str) -> list[dict]:
    """Paris et suivis des jours passés, depuis le nouveau départ, sans cote finale notée. Une seule fois par sélection."""
    out, vus = [], set(faits)
    for sp in SPORTS:
        for f in (f"bankroll_{sp.lower()}.csv", f"bonnes_chances_{sp.lower()}.csv"):
            for r in lire_csv(dossier, f):
                k = (sp, str(r.get("date", ""))[:10], str(r.get("match")), str(r.get("selection")))
                if not DEPART <= k[1] < aujourdhui or k in vus or str(r.get("statut", "")).startswith("Retiré") or r.get("source") == "calculée":
                    continue
                vus.add(k)
                out.append({**r, "sport": sp, "date": k[1], "_k": k})
    return out


def fixture_de(matchs: list[dict], sport, date, match) -> dict | None:
    p = str(match).split(" @ ")
    if len(p) != 2:
        return None
    for m in matchs:
        try:
            jour = heure(m["debut"]).astimezone(ET).date().isoformat()
        except (KeyError, ValueError):
            continue
        if m.get("sport") == sport and jour == date and p[1] in abrevs(sport, m.get("dom")) and p[0] in abrevs(sport, m.get("vis")):
            return m
    return None


def numero_de(numeros: list[dict], sport, joueur, offerts: set) -> str | None:
    """Le numéro OddsPapi du joueur, parmi ceux que Pinnacle offre dans ce match. Même nom, sinon même nom de famille et même
    initiale si un seul joueur correspond."""
    n = mots(joueur)
    if not n:
        return None
    cand = [(str(int(float(x["numero"]))), mots(x.get("nom"))) for x in numeros if x.get("sport") == sport and x.get("numero")]
    cand = [(i, w) for i, w in cand if i in offerts and w]
    exact = {i for i, w in cand if w == n}
    proche = {i for i, w in cand if w[-1] == n[-1] and w[0][:1] == n[0][:1]}
    return next(iter(exact)) if len(exact) == 1 else next(iter(proche)) if not exact and len(proche) == 1 else None


def dernier_prix(hist, debut) -> float | None:
    """Le prix en vigueur au début du match ; None si retiré avant."""
    h = sorted(((heure(x["createdAt"]), x) for x in hist or [] if x.get("createdAt")), key=lambda k: k[0])
    av = [x for q, x in h if q <= debut]
    return float(av[-1]["price"]) if av and av[-1].get("active") is not False and av[-1].get("price") else None


def lignes_pinnacle(d, marches: dict, debut) -> dict:
    """{(type, ligne, numéro du joueur): {issue: prix final}}"""
    out: dict = {}
    for site, b in ((d or {}).get("bookmakers") or {}).items():
        if not str(site).startswith("pinnacle"):
            continue
        for mid, m in (b.get("markets") or {}).items():
            if str(mid) not in marches:
                continue
            ty, ligne, noms = marches[str(mid)]
            for oid, oc in (m.get("outcomes") or {}).items():
                for pid, hist in (oc.get("players") or {}).items():
                    p = dernier_prix(hist, debut)
                    if p and p > 1 and str(oid) in noms:
                        out.setdefault((ty, ligne, str(pid)), {})[noms[str(oid)]] = p
    return out


def _nb(x) -> float | None:
    try:
        v = float(str(x).replace(",", "."))
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def sans_marge(x: float, y: float, sport: str) -> float:
    """Chances du côté x (1 / cote), marge enlevée : proportion en NBA, « puissance » en NFL et en LNH. Même calcul que juge.py."""
    if sport == "NBA":
        return x / (x + y)
    lo, hi = 0.5, 4.0
    for _ in range(50):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if x ** k + y ** k > 1 else (lo, k)
    return x ** ((lo + hi) / 2)


def chances_finales(r: dict, lg: dict, match: dict, numeros) -> tuple[float | None, str]:
    """(chances du pari selon la dernière cote de Pinnacle, marge enlevée ; état)."""
    sport, sel, marche = r["sport"], str(r.get("selection") or ""), str(r.get("marche") or "")
    dom, vis = abrevs(sport, match["dom"]), abrevs(sport, match["vis"])
    bas = sel.lower()

    def juste(px, a, b):
        if not px or a not in px or b not in px:
            return None, "Pinnacle n'avait plus cette ligne"
        x, y = 1 / px[a], 1 / px[b]
        return (round(sans_marge(x, y, sport), 4), "ok") if 1.0 <= x + y <= 1.2 else (None, "prix douteux")

    if marche == "Gagnant":
        eq = sel.split()[0] if sel else ""
        a, b = ("1", "2") if eq in dom else ("2", "1") if eq in vis else ("", "")
        return juste(next((v for (t, _, j), v in lg.items() if t == "moneyline" and j == "0"), None), a, b)
    if marche in ("Écart", "Puck line"):
        p = sel.split()
        pt = _nb(p[-1]) if len(p) >= 2 else None
        if pt is None or not (p[0] in dom or p[0] in vis):
            return None, "pari pas reconnu"
        h = pt if p[0] in dom else -pt                  # chez OddsPapi, la ligne est celle de l'équipe à domicile
        px = next((v for (t, l, j), v in lg.items() if t != "totals" and t != "moneyline" and j == "0" and l is not None and abs(l - h) < 1e-6), None)
        return juste(px, *(("1", "2") if p[0] in dom else ("2", "1")))
    plus = "plus de" in bas
    if not plus and "moins de" not in bas:
        return None, "pari pas reconnu"
    a, b = ("Over", "Under") if plus else ("Under", "Over")
    pt = _nb(r.get("point"))
    if pt is None:
        t = re.search(r"(?:plus|moins) de (\d+(?:[.,]\d+)?)", bas)
        pt = _nb(t.group(1)) if t else None
    if pt is None:
        return None, "pari pas reconnu"
    if marche == "Total":
        return juste(next((v for (t, l, j), v in lg.items() if t == "totals" and j == "0" and l is not None and abs(l - pt) < 1e-6), None), a, b)
    stats = STATS.get(str(r.get("stat") or "")) or STATS.get(marche) or STATS.get(marche.removeprefix("player_"))
    if not stats:
        return None, "stat pas suivie"
    types = {f"playertotals-{s}" for s in stats}
    num = numero_de(numeros, sport, r.get("joueur") or re.split(r" · | (?:plus|moins) de ", sel)[0], {j for (t, _, j) in lg if t in types})
    if num is None:
        return None, "joueur absent chez Pinnacle"
    return juste(next((v for (t, l, j), v in lg.items() if t in types and j == num and l is not None and abs(l - pt) < 1e-6), None), a, b)


def liste_marches(cle, dossier) -> dict:
    """{numéro du marché: (type, ligne, {numéro de l'issue: nom})}. Relue une fois par mois."""
    l = lire_csv(dossier, F_MAR)
    vieux = not l or (datetime.now(ET) - heure(l[0]["lu_le"])).days >= 28
    if vieux:
        c, mk = demander(cle, "markets")
        neuf = []
        for m in mk or []:
            ty = str(m.get("marketType") or "").lower()
            prop = ty.startswith("playertotals-") and ty[13:] in _STATS_UTILES and m.get("playerProp")
            equipe = not m.get("playerProp") and (ty in ("moneyline", "totals") or "spread" in ty or "handicap" in ty)
            if str(m.get("period") or "").lower() in COMPLET and (prop or equipe):
                neuf.append({"id": m["marketId"], "type": ty, "ligne": m.get("handicap"), "lu_le": datetime.now(ET).isoformat(timespec="seconds"),
                             "issues": "|".join(f"{o.get('outcomeId')}={o.get('outcomeName')}" for o in m.get("outcomes", []))})
        if neuf:
            ecrire_csv(dossier, F_MAR, C_MAR, neuf)
            l = neuf
        else:
            print("liste des marches pas lue :", c, flush=True)
    return {str(x["id"]): (x["type"], _nb(x["ligne"]), dict(p.split("=", 1) for p in str(x["issues"]).split("|") if "=" in p)) for x in l}


def noter(cle: str, dossier: str, maintenant: datetime | None = None) -> int:
    maintenant = maintenant or datetime.now(ET)
    auj = maintenant.date().isoformat()
    clo = lire_csv(dossier, F_CLO)
    faits = {(x["sport"], x["date"], x["match"], x["selection"]) for x in clo}
    paris = paris_a_noter(dossier, faits, auj)
    matchs, numeros = lire_csv(dossier, F_MATCHS), lire_csv(dossier, F_NUM)
    par_match: dict = {}
    for r in paris:
        par_match.setdefault((r["sport"], r["date"], r["match"]), []).append(r)
    print(len(paris), "paris a comparer,", len(par_match), "matchs", flush=True)
    neuf, marches, lus = [], None, 0
    ligne = lambda r, p, etat: {**dict(zip(C_CLO, r["_k"])), "p_pinnacle": "" if p is None else p, "etat": etat,
                                "note_le": maintenant.isoformat(timespec="minutes")}
    for (sp, date, match), l in sorted(par_match.items(), key=lambda k: k[0][1]):
        trop_tard = (maintenant.date() - datetime.fromisoformat(date).date()).days >= JOURS_ESSAI
        m = fixture_de(matchs, sp, date, match)
        if m is None or lus >= MATCHS_MAX:
            if m is None and trop_tard:
                neuf += [ligne(r, None, "match pas trouvé") for r in l]
            continue
        if marches is None:
            marches = liste_marches(cle, dossier)
            if not marches:
                break
        if lus:
            time.sleep(5.5)
        lus += 1
        c, d = demander(cle, "historical-odds", fixtureId=m["fixture"], bookmakers="pinnacle")
        if c != 200:
            print(sp, date, match, "reponse", c, flush=True)
            if trop_tard:
                neuf += [ligne(r, None, "pas de réponse") for r in l]
            continue
        lg = lignes_pinnacle(d, marches, heure(m["debut"]))
        for r in l:
            neuf.append(ligne(r, *chances_finales(r, lg, m, numeros)))
    if neuf:
        ecrire_csv(dossier, F_CLO, C_CLO, clo + neuf)
    print(len(neuf), "notes, dont", sum(x["etat"] == "ok" for x in neuf), "avec une cote finale", flush=True)
    return len(neuf)


if __name__ == "__main__":
    k = os.environ.get("ODDSPAPI_KEY", "").strip()
    if not k:
        sys.exit("Secret ODDSPAPI_KEY absent")
    noter(k, sys.argv[1] if len(sys.argv) > 1 else ".")
