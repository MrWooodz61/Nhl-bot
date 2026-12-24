"""24 déc., 17 h 45 : LA FORME (10 et 20 derniers matchs) AIDE-T-ELLE PINNACLE ? (branche etude-sources, à part du bot). Demande de Jérémy.
Janvier à juin 2026, NBA et LNH : props de joueurs chez Pinnacle, et feuilles de match de la saison 2025-26. La suite (octobre à aujourd'hui) est déjà lue.
La clé vient des secrets et n'est jamais écrite. Coût : 3 requêtes comptées (markets, 2 listes de matchs) ; historical-odds est gratuit.

RÈGLES FIXÉES D'AVANCE. Moment « mise » : 14 h 01, ou 60 min avant si le match commence avant 15 h. Une ligne par joueur, match et stat (la plus proche
de 50/50). Forme = part des 10 (au moins 8) et des 20 (au moins 15) derniers matchs joués où il a dépassé la ligne. Mesure principale : une régression
avec les chances de Pinnacle fixées ; la forme compte seulement si son effet est clairement au-dessus de zéro de janvier à juin ET d'octobre à décembre,
dans le même sens. On compare aussi réel et prévu pour « 6 sur 10 et plus » et « 4 sur 10 et moins »."""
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
FIN = time.time() + float(os.environ.get("MINUTES", "165")) * 60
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
FBN, FBL = "etude_bet365_forme_boites_nba.csv", "etude_bet365_forme_boites_lnh.csv"
CBN = ["game", "date", "dom", "vis", "equipe", "joueur", "MIN", "PTS", "REB", "AST", "3PT"]
CBL = ["game", "date", "dom", "vis", "equipe", "id", "nom", "toi", "g", "a", "tirs"]
CV = ["sport", "fixture", "debut", "dom", "vis", "etat", "pin"]


def boites_nba():
    vus, j, n = {x["game"] for x in deja(FBN)}, datetime(2025, 11, 15), 0
    while j < datetime(2026, 6, 30):
        for ev in js(f"{ESPN}/scoreboard?dates={j:%Y%m%d}&limit=50").get("events", []):
            if ev["id"] in vus or not ev.get("status", {}).get("type", {}).get("completed"):
                continue
            e = {c["homeAway"]: c["team"]["displayName"] for c in ev["competitions"][0]["competitors"]}
            out = []
            for eq in js(f"{ESPN}/summary?event={ev['id']}").get("boxscore", {}).get("players", []):
                for bloc in eq.get("statistics", []):
                    lab = [str(x).upper() for x in (bloc.get("labels") or bloc.get("names") or [])]
                    for p in bloc.get("athletes") or []:
                        v = dict(zip(lab, p.get("stats") or []))
                        if "PTS" in v and not p.get("didNotPlay"):
                            out.append({"game": ev["id"], "date": ev["date"], "dom": e.get("home"), "vis": e.get("away"), "equipe": eq.get("team", {}).get("abbreviation"),
                                        "joueur": p.get("athlete", {}).get("displayName"), "3PT": str(v.get("3PT", "")).split("-")[0],
                                        **{k: v.get(k) for k in ("MIN", "PTS", "REB", "AST")}})
            if out:
                ajouter(FBN, CBN, out)
                n += 1
        j += timedelta(days=1)
    print("boites NBA", n, flush=True)


def boites_lnh():
    vus, n = {x["game"] for x in deja(FBL)}, 0
    ids = [2025020000 + i for i in range(300, 1313)] + [2025030000 + 100 * r + 10 * s_ + m for r, ns in ((1, 8), (2, 4), (3, 2), (4, 1)) for s_ in range(1, ns + 1) for m in range(1, 8)]
    for i, gid in enumerate(ids):
        b = {} if str(gid) in vus else js(f"{NHL}/gamecenter/{gid}/boxscore")
        if b.get("gameState") not in ("OFF", "FINAL"):
            continue
        d, v = b["homeTeam"], b["awayTeam"]
        nom = lambda t_: f"{(t_.get('placeName') or {}).get('default', '')} {(t_.get('commonName') or {}).get('default', '')}".strip()
        ajouter(FBL, CBL, [{"game": gid, "date": b.get("startTimeUTC"), "dom": nom(d), "vis": nom(v), "equipe": (d if c == "homeTeam" else v).get("abbrev"),
                            "id": p.get("playerId"), "nom": (p.get("name") or {}).get("default"), "toi": p.get("toi"), "g": p.get("goals"), "a": p.get("assists"), "tirs": p.get("sog")}
                           for c in ("homeTeam", "awayTeam") for g in ("forwards", "defense") for p in ((b.get("playerByGameStats") or {}).get(c) or {}).get(g) or []])
        n += 1
        if n % 200 == 1:
            print("boites LNH", i, n, CODES, flush=True)
    print("boites LNH", n, flush=True)


def cotes():
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {str(m["marketId"]): (str(m.get("marketType")), m.get("handicap"), {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
               for m in mk if m.get("playerProp") and str(m.get("period") or "").lower() in COMPLET and str(m.get("marketType")) in
               {f"playertotals-{x}" for x in ("points", "rebounds", "assists", "3pointers", "goals", "shotsongoal")}}
    vus, l = {x["fixture"] for x in deja(FV)}, []
    for sp, lid in (("NBA", 132), ("LNH", 234)):
        time.sleep(10)
        c, fx = lire("fixtures", **{"tournamentId": lid, "statusId": 2, "from": "2026-01-08T00:00:00Z", "to": "2026-07-01T00:00:00Z"})
        g = [(sp, str(f["fixtureId"]), t(f["startTime"]).astimezone(ET).isoformat(), f.get("participant1Name"), f.get("participant2Name")) for f in fx or [] if f.get("startTime")] if c == 200 else []
        print(sp, "liste", c, len(g), flush=True)
        l.append(sorted(g, key=lambda x: x[2], reverse=True))
    if len(l) == 2:          # en alternance : si le temps manque, les deux sports ont leur part
        n = max(map(len, l))
        a_lire = [g[k] for k in range(n) for g in l if k < len(g)]
    for k, (sp, fid, deb, dom, vis) in enumerate(a_lire):
        if fid in vus:
            continue
        if time.time() > FIN:
            print("temps ecoule", k, len(a_lire), flush=True)
            break
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers="pinnacle")
        base = {"sport": sp, "fixture": fid, "debut": deb, "dom": dom, "vis": vis, "etat": c, "pin": 0}
        lignes = {}
        if c == 200:
            debut = datetime.fromisoformat(deb).astimezone(ET)
            q = debut.replace(hour=14, minute=1, second=0, microsecond=0)
            lim = {"mise": q if debut - q >= timedelta(minutes=59) else debut - timedelta(minutes=60), "fin": debut}
            for b in ((d or {}).get("bookmakers") or {}).values():
                for mid, m in (b.get("markets") or {}).items():
                    if str(mid) not in marches:
                        continue
                    ty, ligne, noms = marches[str(mid)]
                    for oid, oc in (m.get("outcomes") or {}).items():
                        for pid, hist in (oc.get("players") or {}).items():
                            p = prix_a(hist, lim)
                            if any(p.values()):
                                cle = (ty, ligne, noms.get(str(oid), str(oid)), pid)
                                lignes[cle] = {"sport": sp, "fixture": fid, "type": ty, "ligne": ligne, "issue": cle[2], "joueur_id": pid, **{f"pin_{n_}": x for n_, x in p.items()}}
        if lignes:
            ajouter(f"etude_bet365_forme_{sp}.csv", CC, list(lignes.values()))
        ajouter(FV, CV, [{**base, "pin": len(lignes)}])
        if k % 40 == 0:
            print(k, len(a_lire), sp, deb[:10], c, len(lignes), flush=True)
        time.sleep(max(0.5, 5.6 - (time.time() - t0)))


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    def sur(f):
        try:
            f()
        except Exception as err:
            print("arret", f.__name__, type(err).__name__, "ligne", err.__traceback__.tb_lineno, flush=True)
    fils = [threading.Thread(target=sur, args=(f,), daemon=True) for f in (boites_nba, boites_lnh)]
    [x.start() for x in fils]
    sur(cotes)
    [x.join(timeout=20 * 60) for x in fils]
