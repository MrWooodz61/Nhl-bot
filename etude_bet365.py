"""24 déc. : GRAND TEST (branche etude-sources), à part du bot. Télécharge les anciennes cotes bet365 et Pinnacle des props NBA
de la saison 2026-27 et les feuilles de match ESPN. Aucune analyse ici. La clé vient des secrets et n'est jamais écrite.
Coût : 2 requêtes comptées (markets, fixtures). historical-odds est gratuit, 1 appel aux 6 s au plus.
Reprend où il était rendu : un match déjà dans le fichier n'est pas relu.

RÈGLES D'ANALYSE FIXÉES D'AVANCE (23 déc. 2026, avant d'avoir vu une seule donnée) :
- Une prop compte si bet365 et Pinnacle ont la MÊME ligne au même moment et si Pinnacle a les deux côtés.
- Vraies chances = Pinnacle sans sa marge (proportionnel ; méthode « puissance » en vérification).
- Avantage = chances x cote bet365 - 1. Tranches : < 0, 0 à 3 %, 3 à 6 %, 6 à 12 %, > 12 %.
- Moments : 14 h 01, 18 h 31 et 30 min avant le match. Moment principal : 14 h 01.
- Résultat principal : rendement à mise égale des paris de 3 à 12 %, cotes 1,50 à 3,50, max 1 par joueur et par match
  (le plus grand avantage), intervalle 95 % par match (bootstrap). Aussi : plus de / moins de séparés, et CLV mesuré avec
  la fermeture de Pinnacle.
- Joueur absent = pari remboursé."""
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
FC, FB, FM = "etude_bet365_cotes.csv", "etude_bet365_boites.csv", "etude_bet365_matchs.csv"
MOMENTS = ("14h01", "18h31", "T30", "fin")
CC = ["fixture", "stat", "ligne", "joueur_id"] + [f"{s}_{c}_{m}" for s in ("b365", "pin") for c in ("plus", "moins") for m in MOMENTS]
CM = ["fixture", "debut", "vis", "dom", "etat", "props"]
CB = ["espn_id", "date", "equipe", "adv", "joueur", "ordre", "MIN", "PTS", "REB", "AST", "3PT"]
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
    vus = {x["fixture"] for x in deja(FM)}
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {}
    for m in mk:
        if m.get("marketType") in STATS and m.get("playerProp") and str(m.get("period") or "result") in ("result", "fulltime"):
            marches[str(m["marketId"])] = (STATS[m["marketType"]], m.get("handicap"),
                                           {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
    time.sleep(2)
    c, fx = lire("fixtures", **{"tournamentId": 132, "statusId": 2, "from": "2026-10-20T00:00:00Z"})
    if c != 200:
        return print("fixtures", c)
    fx = sorted((f for f in fx if str(f.get("startTime")) >= "2026-10-20"), key=lambda f: str(f["startTime"]), reverse=True)
    print(len(fx), "matchs,", len(vus), "deja lus", flush=True)
    for k, f in enumerate(fx):
        fid = str(f["fixtureId"])
        if fid in vus:
            continue
        if time.time() > FIN:
            print("temps ecoule, on reprendra", flush=True)
            break
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers="bet365,pinnacle")
        debut = t(f["startTime"]).astimezone(ET)
        a = lambda h, m: debut.replace(hour=h, minute=m, second=0)
        lim = {"14h01": a(14, 1), "18h31": a(18, 31), "T30": debut - timedelta(minutes=30), "fin": debut}
        lim = {n: (x if x <= debut else None) for n, x in lim.items()}
        lignes = {}
        for site, b in ((d or {}).get("bookmakers") or {}).items():
            pre = {"bet365": "b365", "pinnacle": "pin"}.get(site.split("+")[0])
            for mid, m in (b.get("markets") or {}).items() if pre else ():
                if str(mid) not in marches:
                    continue
                stat, ligne, noms = marches[str(mid)]
                for oid, oc in (m.get("outcomes") or {}).items():
                    cote = {"Over": "plus", "Under": "moins"}.get(noms.get(str(oid)))
                    for pid, hist in (oc.get("players") or {}).items() if cote else ():
                        l = lignes.setdefault((stat, ligne, pid), {"fixture": fid, "stat": stat, "ligne": ligne, "joueur_id": pid})
                        for n, p in prix_a(hist, lim).items():
                            l[f"{pre}_{cote}_{n}"] = p
        # on garde les lignes que Pinnacle a offertes à un moment ou l'autre
        g = [l for l in lignes.values() if any(l.get(f"pin_{c_}_{m}") for c_ in ("plus", "moins") for m in MOMENTS)]
        if g:
            ajouter(FC, CC, g)
        if c in (200, 404):
            ajouter(FM, CM, [{"fixture": fid, "debut": debut.isoformat(), "vis": f.get("participant2Name"), "dom": f.get("participant1Name"),
                              "etat": c, "props": len(g)}])
        else:
            print(fid, "reponse", c, flush=True)
        if k % 20 == 0:
            print(k, str(f["startTime"])[:10], len(g), "props", round(time.time() - t0, 1), "s", flush=True)
        del d, lignes
        gc.collect()
        time.sleep(max(0.5, 6 - (time.time() - t0)))


def boites():
    vus = {x["espn_id"] for x in deja(FB)}
    j, evs = datetime(2026, 10, 20), []

    def js(url, **p):
        for _ in range(3):
            try:
                r = requests.get(url, params=p, timeout=40)
                if r.status_code == 200:
                    return r.json()
            except (requests.RequestException, ValueError):
                pass
            time.sleep(2)
        return {}
    jours = [j + timedelta(days=i) for i in range((datetime.now() - j).days + 1)]
    with ThreadPoolExecutor(4) as ex:
        for d in ex.map(lambda x: js(f"{ESPN}/scoreboard", dates=f"{x:%Y%m%d}"), jours):
            evs += [e for e in d.get("events", []) if e["competitions"][0]["status"]["type"]["state"] == "post"]
    evs = [e for e in {e["id"]: e for e in evs}.values() if e["id"] not in vus]

    def une(e):
        nb = lambda v: re.split(r"(?<=\d)-", str(v))[0] if str(v) not in ("--", "-", "") else ""
        out, box = [], js(f"{ESPN}/summary", event=e["id"]).get("boxscore", {}).get("players", [])
        eqs = [x.get("team", {}).get("displayName") for x in box]
        for i, x in enumerate(box):
            for b in x.get("statistics", []):
                L = [str(v).upper() for v in b.get("labels") or b.get("names") or []]
                for k, at in enumerate(b.get("athletes") or []):
                    s = at.get("stats") or []
                    if "PTS" not in L or len(s) != len(L) or at.get("didNotPlay"):
                        continue
                    out.append({"espn_id": e["id"], "date": t(e["date"]).astimezone(ET).isoformat(), "equipe": eqs[i], "adv": eqs[1 - i] if len(eqs) == 2 else "",
                                "joueur": at.get("athlete", {}).get("displayName"), "ordre": k, **{c: nb(s[L.index(c)]) for c in ("MIN", "PTS", "REB", "AST", "3PT")}})
        return out
    with ThreadPoolExecutor(4) as ex:
        for g in ex.map(une, evs):
            if g:
                ajouter(FB, CB, g)
    print("boites", len(evs), flush=True)


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    boites()
    try:
        cotes()
    except Exception as err:
        print("arret", type(err).__name__, "ligne", err.__traceback__.tb_lineno, flush=True)
