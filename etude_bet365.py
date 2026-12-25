"""25 déc. : LES PARIS DE MATCH de janvier à juin 2026 (branche etude-sources, à part du bot). Demande de Jérémy.
Gagnant, écart et total, NBA et LNH, chez Pinnacle puis bet365, et le pointage final. La suite (sept. à aujourd'hui) est déjà lue.
La clé vient des secrets et n'est jamais écrite. Coût : 1 requête comptée (markets) ; historical-odds est gratuit.

RÈGLES FIXÉES D'AVANCE. Moment « mise » : 14 h 01, ou 60 min avant si le match commence avant 15 h ; et 30 min avant le match (T30).
1) Poids du modèle maison 0, 5, 10, 15 et 25 % : le meilleur est celui qui a la plus petite erreur sur la ligne principale ; on change d'avis
   seulement si un poids au-dessus de 0 bat 0 % de janvier à juin ET d'octobre à décembre.
2) Paris : avantage de 3 à 12 % contre Pinnacle, cote bet365 de 1,50 à 3,50, un par match et par sorte. « Ça marche » seulement si le
   rendement est positif dans les deux périodes. Le moment T30 est jugé sur janvier à juin seul (il a été repéré sur oct. à déc.)."""
import csv, gc, os, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ET = ZoneInfo("America/Toronto")
STATS = {"playertotals-points": "PTS", "playertotals-rebounds": "REB", "playertotals-assists": "AST", "playertotals-3pointers": "3PT"}
FB, FV, FM = "etude_bet365_max_boites.csv", "etude_bet365_forme_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("mise", "fin")
SITES = {"pinnacle": "pin"}
COMPLET = ("", "result", "fulltime", "fulltime+overtime")
CC = ["sport", "fixture", "type", "joueur_id", "ligne", "issue"] + [f"{s}_{m}" for s in SITES.values() for m in MOMENTS]
CB = ["espn_id", "date", "equipe", "adv", "joueur", "ordre", "MIN", "PTS", "REB", "AST", "3PT", "STL", "BLK"]
FIN = time.time() + float(os.environ.get("MINUTES", "185")) * 60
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




CODES = {}


def js(url):
    """Une demande à la fois, environ 1 par seconde ; attend plus longtemps si le site dit « trop vite »."""
    for k in range(6):
        att = 5 * (k + 1)
        try:
            r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            CODES[r.status_code] = CODES.get(r.status_code, 0) + 1
            if r.status_code == 200:
                time.sleep(0.6)
                return r.json()
            if r.status_code == 404:
                return {}
            if str(r.headers.get("Retry-After", "")).isdigit():
                att = min(90, int(r.headers["Retry-After"]) + 1)
        except (requests.RequestException, ValueError) as err:
            CODES[type(err).__name__] = CODES.get(type(err).__name__, 0) + 1
        time.sleep(att)
    return {}



NHL = "https://api-web.nhle.com/v1"
FVU, FCO, FPO = "etude_bet365_matchs26_vus.csv", "etude_bet365_matchs26.csv", "etude_bet365_matchs26_pointages.csv"
CO = ["sport", "fixture", "site", "type", "ligne", "issue", "mise", "T30", "fin"]
CVU = ["sport", "fixture", "debut", "dom", "vis", "pinnacle", "bet365", "n_pinnacle", "n_bet365"]
CPO = ["sport", "game", "date", "dom", "vis", "pd", "pv", "fin"]


def pointages():
    vus, j, n = {x["game"] for x in deja(FPO)}, datetime(2025, 10, 7), 0
    while j < datetime(2026, 6, 30):
        out = []
        for ev in js(f"{ESPN}/scoreboard?dates={j:%Y%m%d}&limit=50").get("events", []):
            if ev["id"] in vus or not ev.get("status", {}).get("type", {}).get("completed"):
                continue
            e = {c["homeAway"]: c for c in ev["competitions"][0]["competitors"]}
            out.append({"sport": "NBA", "game": ev["id"], "date": ev["date"], "dom": e["home"]["team"]["displayName"], "vis": e["away"]["team"]["displayName"],
                        "pd": e["home"].get("score"), "pv": e["away"].get("score"), "fin": ev["status"]["type"].get("shortDetail")})
        for g in js(f"{NHL}/score/{j:%Y-%m-%d}").get("games", []):
            if str(g["id"]) in vus or g.get("gameState") not in ("OFF", "FINAL") or g.get("gameType") not in (2, 3):
                continue
            d, v = g["homeTeam"], g["awayTeam"]
            nom = lambda x: (x.get("name") or {}).get("default")
            out.append({"sport": "LNH", "game": g["id"], "date": g.get("startTimeUTC"), "dom": nom(d), "vis": nom(v), "pd": d.get("score"), "pv": v.get("score"),
                        "fin": (g.get("gameOutcome") or {}).get("lastPeriodType")})
        if out:
            ajouter(FPO, CPO, out)
            n += len(out)
        j += timedelta(days=1)
    print("pointages", n, CODES, flush=True)


def cotes():
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {str(m["marketId"]): (str(m.get("marketType")), m.get("handicap"), {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
               for m in mk if not m.get("playerProp") and str(m.get("period") or "").lower() in COMPLET and str(m.get("marketType")) in ("moneyline", "spreads", "totals")}
    print("marches", len(marches), flush=True)
    vus, l = {x["fixture"] for x in deja(FVU)}, {"NBA": [], "LNH": []}
    for x in deja("etude_bet365_forme_vus.csv"):          # la liste des matchs est déjà lue : pas de requête de plus
        if x["etat"] == "200" and x["fixture"] not in vus:
            l[x["sport"]].append(x)
    n = max(map(len, l.values()))
    a_lire = [l[sp][k] for k in range(n) for sp in l if k < len(l[sp])]
    print("a lire", len(a_lire), flush=True)
    for k, f in enumerate(a_lire):
        if time.time() > FIN:
            print("temps ecoule", k, len(a_lire), flush=True)
            break
        debut = datetime.fromisoformat(f["debut"]).astimezone(ET)
        q = debut.replace(hour=14, minute=1, second=0, microsecond=0)
        lim = {"mise": q if debut - q >= timedelta(minutes=59) else debut - timedelta(minutes=60), "T30": debut - timedelta(minutes=30), "fin": debut}
        vu = {x: f[x] for x in ("sport", "fixture", "debut", "dom", "vis")}
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=f["fixture"], bookmakers="pinnacle,bet365")      # les deux sites dans la même demande
        lignes = []
        for site, b in ((d or {}).get("bookmakers") or {}).items() if c == 200 else ():
            site = site.split("+")[0]
            for mid, m in (b.get("markets") or {}).items():
                if str(mid) not in marches:
                    continue
                ty, ligne, noms = marches[str(mid)]
                for oid, oc in (m.get("outcomes") or {}).items():
                    for hist in (oc.get("players") or {}).values():
                        p = prix_a(hist, lim)
                        if any(p.values()):
                            lignes.append({"sport": f["sport"], "fixture": f["fixture"], "site": site, "type": ty, "ligne": ligne, "issue": noms.get(str(oid), str(oid)), **p})
        if lignes:
            ajouter(FCO, CO, lignes)
        for site in ("pinnacle", "bet365"):
            vu[site], vu["n_" + site] = c, sum(x["site"] == site for x in lignes)
        time.sleep(max(0.5, 5.6 - (time.time() - t0)))
        ajouter(FVU, CVU, [vu])
        if k % 40 == 0:
            print(k, len(a_lire), f["sport"], f["debut"][:10], vu["pinnacle"], vu["n_pinnacle"], vu["bet365"], vu["n_bet365"], flush=True)


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    def sur(f):
        try:
            f()
        except Exception as err:
            print("arret", f.__name__, type(err).__name__, "ligne", err.__traceback__.tb_lineno, flush=True)
    fils = [threading.Thread(target=sur, args=(f,), daemon=True) for f in (pointages,)]
    [x.start() for x in fils]
    sur(cotes)
    [x.join(timeout=20 * 60) for x in fils]
