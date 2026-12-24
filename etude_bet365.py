"""24 déc., 4 h 20 : TEST DE LA SAISON LNH ET NFL (branche etude-sources), à part du bot. Demande de Jérémy : ne pas attendre le 27.
Toutes les lignes bet365, Pinnacle et DraftKings (match complet) de la saison 2026-27 LNH, puis NFL, et les feuilles de match LNH.
La clé vient des secrets et n'est jamais écrite. Coût : 4 requêtes comptées (markets, 2 fixtures, 1 lecture LNH pour des noms) ;
historical-odds est gratuit.

RÈGLES FIXÉES D'AVANCE (avant d'avoir vu les résultats). Moment principal « mise » : 14 h 01, ou 60 min avant si le match commence avant 15 h.
Octobre et novembre servent à CHERCHER, décembre à VÉRIFIER, regardé une seule fois à la fin (NFL : semaines 1 à 11, puis 12 et plus).
1. Piste principale : bet365 paie au moins le juste prix de Pinnacle (marge enlevée, même ligne), une prop par joueur et par match, avantage de
   12 % au plus. On donne combien passent, rendement, intervalle 95 % par match, et l'avantage qui reste contre la fermeture de Pinnacle.
2. Paris de match (gagnant, total, écart) : même règle.
3. Bonnes chances : 70 % et plus, cote d'au moins 1,20, bet365 paie au moins le juste prix.
Joueur absent = remboursé. Un prix plus haut que celui d'une ligne plus difficile est impossible : retiré. Numéro de joueur incertain : retiré.
Une piste ne compte que si la vérification va dans le même sens."""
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
FB, FV, FM = "etude_bet365_max_boites.csv", "etude_bet365_saison_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("veille", "mise", "T30", "fin")
SITES = {"bet365": "b365", "pinnacle": "pin", "draftkings": "dk"}
COMPLET = ("", "result", "fulltime", "fulltime+overtime")
CC = ["sport", "fixture", "type", "joueur_id", "ligne", "issue"] + [f"{s}_{m}" for s in SITES.values() for m in MOMENTS]
CB = ["espn_id", "date", "equipe", "adv", "joueur", "ordre", "MIN", "PTS", "REB", "AST", "3PT", "STL", "BLK"]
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




NHL = "https://api-web.nhle.com/v1"
FL, FN = "etude_bet365_saison_boites_lnh.csv", "etude_bet365_saison_noms.csv"
CL = ["game", "date", "dom", "vis", "equipe", "id", "nom", "pos", "toi", "g", "a", "tirs", "bloqués", "arrets", "tirs_contre", "partant"]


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


def boites():
    vus = {x["game"] for x in deja(FL)}

    def une(n):
        gid = str(2026020000 + n)
        b = {} if gid in vus else js(f"{NHL}/gamecenter/{gid}/boxscore")
        if b.get("gameState") not in ("OFF", "FINAL"):
            return []
        d, v = b.get("homeTeam", {}).get("abbrev"), b.get("awayTeam", {}).get("abbrev")
        out = []
        for cote, eq in (("homeTeam", d), ("awayTeam", v)):
            for grp, l in ((b.get("playerByGameStats") or {}).get(cote) or {}).items():
                for p in l:
                    out.append({"game": gid, "date": b.get("startTimeUTC"), "dom": d, "vis": v, "equipe": eq, "id": p.get("playerId"),
                                "nom": (p.get("name") or {}).get("default"), "pos": p.get("position"), "toi": p.get("toi"), "g": p.get("goals"),
                                "a": p.get("assists"), "tirs": p.get("sog"), "bloqués": p.get("blockedShots"), "arrets": p.get("saves"),
                                "tirs_contre": p.get("shotsAgainst"), "partant": p.get("starter")})
        return out
    n = 0
    for i in range(1, 640):
        g = une(i)
        if g:
            ajouter(FL, CL, g)
            n += 1
        if i in (1, 5, 20) or i % 100 == 0:
            print("boites LNH", i, n, CODES, flush=True)
    noms = []
    for eq in sorted({x["equipe"] for x in deja(FL)}):
        r = js(f"{NHL}/roster/{eq}/20262027")
        for grp in ("forwards", "defensemen", "goalies"):
            noms += [{"source": "nhl", "id": p.get("id"), "nom": f"{p['firstName']['default']} {p['lastName']['default']}", "equipe": eq} for p in r.get(grp) or []]
    ajouter(FN.replace("noms", "alignements"), ["source", "id", "nom", "equipe"], noms)
    print("alignements", len(noms), flush=True)


def noms_en_direct():
    """Une lecture LNH : les noms des joueurs déjà offerts pour les prochains matchs (sert à vérifier les numéros)."""
    c, d = lire("odds-by-tournaments", tournamentIds=234, bookmakers="bet365")
    vus = {}
    for ev in (d if isinstance(d, list) else (d or {}).get("data", []) if isinstance(d, dict) else []):
        for b in (ev.get("bookmakerOdds") or {}).values():
            for mk in (b.get("markets") or {}).values():
                for oc in (mk.get("outcomes") or {}).values():
                    for pid, pl in (oc.get("players") or {}).items():
                        if (pl or {}).get("playerName") and str(pid) != "0":
                            vus[str(pid)] = pl["playerName"]
    ajouter(FN, ["source", "id", "nom", "equipe"], [{"source": "oddspapi", "id": k, "nom": v, "equipe": ""} for k, v in vus.items()])
    print("noms en direct", c, len(vus), flush=True)


def cotes():
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {}
    for m in mk:
        ty = str(m.get("marketType") or "")
        if str(m.get("period") or "").lower() in COMPLET and "first" not in ty and (m.get("playerProp") or ty in ("moneyline", "totals") or "spread" in ty or "handicap" in ty):
            marches[str(m["marketId"])] = (ty, m.get("handicap"), {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
    vus, a_lire = {x["fixture"] for x in deja(FV)}, []
    for sp, lid, dep in (("LNH", 234, "2026-10-01T00:00:00Z"), ("NFL", 31, "2026-09-01T00:00:00Z")):
        time.sleep(10)
        for essai in range(3):
            c, fx = lire("fixtures", **{"tournamentId": lid, "statusId": 2, "from": dep})
            if c != 429:
                break
            time.sleep(20)
        l = [(sp, str(f["fixtureId"]), t(f["startTime"]).astimezone(ET).isoformat(), f.get("participant1Name"), f.get("participant2Name"))
             for f in fx or [] if f.get("startTime")] if c == 200 else []
        print(sp, "fixtures", c, len(l), flush=True)
        a_lire += sorted(l, key=lambda x: x[2], reverse=True)
    time.sleep(10)
    noms_en_direct()
    for k, (sp, fid, deb, dom, vis) in enumerate(a_lire):
        if fid in vus:
            continue
        if time.time() > FIN:
            print("temps ecoule", k, flush=True)
            break
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers=",".join(SITES))
        if c != 200:
            print(sp, fid, "reponse", c, flush=True)
            ajouter(FV, ["sport", "fixture", "debut", "dom", "vis", "etat", "b365", "pin", "dk"], [{"sport": sp, "fixture": fid, "debut": deb, "dom": dom, "vis": vis, "etat": c}])
            time.sleep(6)
            continue
        debut = datetime.fromisoformat(deb).astimezone(ET)
        q = debut.replace(hour=14, minute=1, second=0, microsecond=0)
        lim = {"veille": q - timedelta(days=1), "mise": q if debut - q >= timedelta(minutes=59) else debut - timedelta(minutes=60),
               "T30": debut - timedelta(minutes=30), "fin": debut}
        lignes, vu = {}, {}
        for site, b in ((d or {}).get("bookmakers") or {}).items():
            pre = SITES.get(site.split("+")[0])
            for mid, m in (b.get("markets") or {}).items() if pre else ():
                if str(mid) not in marches:
                    continue
                ty, ligne, noms = marches[str(mid)]
                for oid, oc in (m.get("outcomes") or {}).items():
                    cle = (ty, ligne, noms.get(str(oid), str(oid)))
                    for pid, hist in (oc.get("players") or {}).items():
                        vu[pre] = vu.get(pre, 0) + 1
                        x = lignes.setdefault(cle + (pid,), {"sport": sp, "fixture": fid, "type": ty, "ligne": ligne, "issue": cle[2], "joueur_id": pid})
                        for n, p in prix_a(hist, lim).items():
                            if p and (x.get(f"{pre}_{n}") is None or p < x[f"{pre}_{n}"]):
                                x[f"{pre}_{n}"] = p
        g = [x for x in lignes.values() if any(x.get(f"{s}_{m}") for s in SITES.values() for m in MOMENTS)]
        if g:
            ajouter(f"etude_bet365_saison_{sp}_{deb[:7]}.csv", CC, g)
        ajouter(FV, ["sport", "fixture", "debut", "dom", "vis", "etat", "b365", "pin", "dk"], [{"sport": sp, "fixture": fid, "debut": deb, "dom": dom, "vis": vis, "etat": 200, **vu}])
        if k % 20 == 0:
            print(k, sp, deb[:10], vu, len(g), round(time.time() - t0, 1), "s", flush=True)
        del d, lignes
        gc.collect()
        time.sleep(max(0.5, 5.6 - (time.time() - t0)))


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    def sur(f):
        try:
            f()
        except Exception as err:
            print("arret", f.__name__, type(err).__name__, "ligne", err.__traceback__.tb_lineno, flush=True)
    fil = threading.Thread(target=sur, args=(boites,), daemon=True)      # la LNH et OddsPapi sont lus en même temps
    fil.start()
    sur(cotes)
    fil.join(timeout=30 * 60)
