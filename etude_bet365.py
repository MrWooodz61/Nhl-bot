"""24 déc. : Bet99 contre bet365 (branche etude-sources), à part du bot. Question de Jérémy : est-ce que Bet99 couvre assez de lignes
et paie mieux que bet365, en NBA, LNH et NFL ? Moment « mise » = 14 h 01, ou 60 min avant si le match commence avant 15 h.
La clé vient des secrets et n'est jamais écrite. Coût : 5 requêtes comptées (markets, 2 tournaments, 2 fixtures) ; historical-odds est gratuit."""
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
FB, FV, FM = "etude_bet365_max_boites.csv", "etude_bet365_b99_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("mise", "fin")
SITES = {"bet365": "b365", "pinnacle": "pin", "bet99": "b99"}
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



FC = "etude_bet365_b99_cotes.csv"


def matchs():
    """[(sport, fixture, début)] : 100 matchs NBA, 60 LNH, 40 NFL, les plus récents."""
    out = [("NBA", f["fixture"], f["debut"]) for f in sorted((f for f in deja(FM) if f["etat"] == "200"), key=lambda f: f["debut"], reverse=True)[:100]]
    for sp, sid, mot, n in (("LNH", 15, "nhl", 60), ("NFL", 14, "nfl", 40)):
        c, tn = lire("tournaments", sportId=sid)
        lig = [x for x in tn or [] if mot in f"{x.get('tournamentSlug', '')} {x.get('tournamentName', '')}".lower().replace("-", " ").split()]
        print(sp, c, [(x.get("tournamentId"), x.get("tournamentSlug"), x.get("tournamentName")) for x in lig][:6], flush=True)
        if not lig:
            continue
        lid = next((x for x in lig if str(x.get("tournamentSlug")).lower() == mot), lig[0])["tournamentId"]
        c, fx = lire("fixtures", **{"tournamentId": lid, "statusId": 2, "from": "2026-11-20T00:00:00Z"})
        l = sorted(((f["startTime"], str(f["fixtureId"])) for f in fx or [] if f.get("startTime")), reverse=True) if c == 200 else []
        print(sp, "fixtures", c, len(l), l[:1], l[-1:], flush=True)
        out += [(sp, i, t(d).astimezone(ET).isoformat()) for d, i in l[:n]]
    return out


def cotes():
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {}
    for m in mk:
        ty = str(m.get("marketType") or "")
        if str(m.get("period") or "").lower() in COMPLET and "first" not in ty and (m.get("playerProp") or ty in ("moneyline", "totals") or "spread" in ty or "handicap" in ty):
            marches[str(m["marketId"])] = (ty, m.get("handicap"), {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
    vus = {x["fixture"] for x in deja(FV)}
    for k, (sp, fid, deb) in enumerate(matchs()):
        if fid in vus or time.time() > FIN:
            continue
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers=",".join(SITES))
        if c != 200:
            print(sp, fid, "reponse", c, flush=True)
            ajouter(FV, ["sport", "fixture", "debut", "etat", "b365", "pin", "b99"], [{"sport": sp, "fixture": fid, "debut": deb, "etat": c}])
            time.sleep(6)
            continue
        debut = datetime.fromisoformat(deb).astimezone(ET)
        q = debut.replace(hour=14, minute=1, second=0)
        lim = {"mise": q if debut - q >= timedelta(minutes=59) else debut - timedelta(minutes=60), "fin": debut}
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
        g = [x for x in lignes.values() if any(x.get(f"b99_{m}") or x.get(f"pin_{m}") or x.get(f"b365_{m}") for m in MOMENTS)]
        if g:
            ajouter(FC, CC, g)
        ajouter(FV, ["sport", "fixture", "debut", "etat", "b365", "pin", "b99"], [{"sport": sp, "fixture": fid, "debut": deb, "etat": 200, **vu}])
        if k % 10 == 0:
            print(k, sp, deb[:10], vu, round(time.time() - t0, 1), "s", flush=True)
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
