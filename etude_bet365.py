"""24 déc. : TEST DES LIGNES FACILES (branche etude-sources), à part du bot. Garde TOUTES les lignes bet365 (et Pinnacle) des props
NBA de la saison 2026-27 : points, rebonds, passes, tirs de 3. La clé vient des secrets et n'est jamais écrite.
Coût : 1 requête comptée (markets). historical-odds est gratuit. La liste des matchs vient du premier test.

RÈGLES FIXÉES D'AVANCE (24 déc. 2026, 1 h 05, avant d'avoir vu les données). Moment : 14 h 01.
A. Sans choisir : pour chaque tranche de cote bet365 (1,10-1,20 ; 1,20-1,30 ; 1,30-1,40 ; 1,40-1,50 ; 1,50-1,60), combien passent
   et rendement à mise égale, plus de et moins de séparés, intervalle 95 % par match.
B. En choisissant : chances calculées avec la ligne de Pinnacle du même joueur et de la même stat, étendues aux autres lignes par
   une loi binomiale négative (dispersion apprise sur octobre et novembre seulement). On garde les props à 70 % et plus, cote
   d'au moins 1,20, une par joueur et par match : celle qui a le meilleur avantage. Résultat principal : décembre seulement
   (jamais vu par la loi), pour avantage >= 0, puis >= -3 %. Octobre et novembre sont donnés à titre indicatif.
C. Même chose avec 65 % et 75 %, à titre indicatif.
Joueur absent = pari remboursé."""
import csv, gc, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ET = ZoneInfo("America/Toronto")
STATS = {"playertotals-points": "PTS", "playertotals-rebounds": "REB", "playertotals-assists": "AST", "playertotals-3pointers": "3PT"}
FC, FV, FM = "etude_bet365_toutes.csv", "etude_bet365_toutes_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("14h01", "T30")
CC = ["fixture", "stat", "joueur_id", "ligne", "cote"] + [f"{s}_{m}" for s in ("b365", "pin") for m in MOMENTS]
FIN = time.time() + float(os.environ.get("MINUTES", "150")) * 60
t = lambda x: datetime.fromisoformat(str(x).replace("Z", "+00:00"))


def lire(chemin, **p):
    for essai in range(4):
        try:
            r = requests.get(f"{BASE}/{chemin}", params={**p, "apiKey": CLE}, timeout=180)
        except requests.RequestException as err:            # jamais le texte : il contient l'adresse avec la clé
            print(chemin, type(err).__name__, flush=True)
            time.sleep(15)
            continue
        if r.status_code == 429 and chemin == "historical-odds":
            time.sleep(15)
            continue
        if r.status_code != 200:
            return r.status_code, None
        try:
            return 200, r.json()
        except ValueError:
            time.sleep(10)
    return 0, None


def deja(f):
    if not os.path.exists(f):
        return []
    with open(f, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def ajouter(f, cols, lignes):
    neuf = not os.path.exists(f)
    with open(f, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, cols)
        if neuf:
            w.writeheader()
        w.writerows(lignes)


def prix_a(hist, limites):
    """Le prix en vigueur à chaque moment ; vide si le prix n'existait pas encore ou était retiré."""
    h = sorted(((t(x["createdAt"]), x) for x in hist or [] if x.get("createdAt")), key=lambda k: k[0])
    out = {}
    for nom, lim in limites.items():
        av = [x for q, x in h if q <= lim] if lim else []
        out[nom] = av[-1].get("price") if av and av[-1].get("active") is not False else None
    return out


def cotes():
    vus = {x["fixture"] for x in deja(FV)}
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {}
    for m in mk:
        ty = str(m.get("marketType") or "")
        stat = STATS.get(ty.replace("players-", "playertotals-"))
        if stat and m.get("playerProp") and str(m.get("period") or "result") in ("result", "fulltime"):
            marches[str(m["marketId"])] = (stat, ty.startswith("playertotals-"), m.get("handicap"),
                                           {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
    print(len(marches), "marches", flush=True)
    fx = [f for f in deja(FM) if f["etat"] == "200"]
    print(len(fx), "matchs,", len(vus), "deja lus", flush=True)
    for k, f in enumerate(fx):
        fid = f["fixture"]
        if fid in vus:
            continue
        if time.time() > FIN:
            print("temps ecoule, on reprendra", flush=True)
            break
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers="bet365,pinnacle")
        if c != 200:
            print(fid, "reponse", c, flush=True)
            time.sleep(6)
            continue
        debut = datetime.fromisoformat(f["debut"]).astimezone(ET)
        q = debut.replace(hour=14, minute=1, second=0)
        lim = {"14h01": q if q <= debut else None, "T30": debut - timedelta(minutes=30)}
        lignes = {}
        for site, b in ((d or {}).get("bookmakers") or {}).items():
            pre = {"bet365": "b365", "pinnacle": "pin"}.get(site.split("+")[0])
            for mid, m in (b.get("markets") or {}).items() if pre else ():
                if str(mid) not in marches:
                    continue
                stat, total, ligne, noms = marches[str(mid)]
                for oid, oc in (m.get("outcomes") or {}).items():
                    nom = noms.get(str(oid), "").strip()
                    if total:
                        cote, l_ = {"Over": "plus", "Under": "moins"}.get(nom), ligne
                    else:                       # « 15+ » = plus de 14,5
                        cote, l_ = ("plus", int(nom[:-1]) - 0.5) if nom.endswith("+") and nom[:-1].isdigit() else (None, None)
                    if not cote or l_ is None:
                        continue
                    for pid, hist in (oc.get("players") or {}).items():
                        x = lignes.setdefault((stat, pid, float(l_), cote), {"fixture": fid, "stat": stat, "joueur_id": pid, "ligne": float(l_), "cote": cote})
                        for n, p in prix_a(hist, lim).items():
                            if p and (x.get(f"{pre}_{n}") is None or p > x[f"{pre}_{n}"]):
                                x[f"{pre}_{n}"] = p
        g = [x for x in lignes.values() if any(x.get(f"{s}_{m}") for s in ("b365", "pin") for m in MOMENTS)]
        if g:
            ajouter(FC, CC, g)
        ajouter(FV, ["fixture", "n"], [{"fixture": fid, "n": len(g)}])
        if k % 20 == 0:
            print(k, f["debut"][:10], len(g), "lignes", round(time.time() - t0, 1), "s", flush=True)
        del d, lignes
        gc.collect()
        time.sleep(max(0.5, 6 - (time.time() - t0)))


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    try:
        cotes()
    except Exception as err:
        print("arret", type(err).__name__, "ligne", err.__traceback__.tb_lineno, flush=True)
