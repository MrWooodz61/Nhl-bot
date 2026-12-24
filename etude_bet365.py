"""24 déc. : TEST AU MAXIMUM (branche etude-sources), à part du bot. Toutes les lignes bet365 de la saison NBA 2026-27 : props simples et
combinées, vols, contres, double-double, gagnant, écarts, totaux (match complet), avec Pinnacle et DraftKings comme références, et les
feuilles ESPN avec vols et contres. La clé vient des secrets et n'est jamais écrite. Coût : 1 requête comptée (markets).

RÈGLES FIXÉES D'AVANCE (24 déc. 2026, 1 h 10, avant d'avoir vu les données). Moment principal : 14 h 01.
Octobre et novembre servent à CHERCHER ; décembre sert à VÉRIFIER et n'est regardé qu'une fois, à la fin.
A. Sans choisir : par type de pari et par tranche de cote bet365, combien passent et rendement à mise égale.
B. Chances de référence : Pinnacle sans marge si même ligne ; sinon DraftKings sans marge si les deux côtés ; sinon ligne de Pinnacle
   étendue par une loi binomiale négative (dispersion apprise sur octobre et novembre).
C. « Bonnes chances » : 70 % et plus, cote d'au moins 1,20. « Presque sûrs » : 80, 85 et 90 % et plus, cote d'au moins 1,05.
   Une prop par joueur et par match (le meilleur avantage). On donne : combien passent, prévu, rendement, intervalle 95 % par match.
D. Une piste trouvée en octobre-novembre ne compte que si décembre va dans le même sens.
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
FB, FV, FM = "etude_bet365_max_boites.csv", "etude_bet365_max_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("14h01", "T30", "fin")
SITES = {"bet365": "b365", "pinnacle": "pin", "draftkings": "dk"}
COMPLET = ("", "result", "fulltime", "fulltime+overtime")
CC = ["fixture", "type", "joueur_id", "ligne", "issue"] + [f"{s}_{m}" for s in SITES.values() for m in MOMENTS]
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


def cotes():
    vus = {x["fixture"] for x in deja(FV)}
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {}
    for m in mk:
        ty = str(m.get("marketType") or "")
        if str(m.get("period") or "").lower() in COMPLET and "first" not in ty and (m.get("playerProp") or ty in ("moneyline", "totals") or "spread" in ty or "handicap" in ty):
            marches[str(m["marketId"])] = (ty, m.get("handicap"), {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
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
        c, d = lire("historical-odds", fixtureId=fid, bookmakers=",".join(SITES))
        if c != 200:
            print(fid, "reponse", c, flush=True)
            time.sleep(6)
            continue
        debut = datetime.fromisoformat(f["debut"]).astimezone(ET)
        q = debut.replace(hour=14, minute=1, second=0)
        lim = {"14h01": q if q <= debut else None, "T30": debut - timedelta(minutes=30), "fin": debut}
        lignes = {}
        for site, b in ((d or {}).get("bookmakers") or {}).items():
            pre = SITES.get(site.split("+")[0])
            for mid, m in (b.get("markets") or {}).items() if pre else ():
                if str(mid) not in marches:
                    continue
                ty, ligne, noms = marches[str(mid)]
                for oid, oc in (m.get("outcomes") or {}).items():
                    cle = (ty, ligne, noms.get(str(oid), str(oid)))
                    for pid, hist in (oc.get("players") or {}).items():
                        x = lignes.setdefault(cle + (pid,), {"fixture": fid, "type": ty, "ligne": ligne, "issue": cle[2], "joueur_id": pid})
                        for n, p in prix_a(hist, lim).items():
                            if p and (x.get(f"{pre}_{n}") is None or p > x[f"{pre}_{n}"]):
                                x[f"{pre}_{n}"] = p
        g = [x for x in lignes.values() if any(x.get(f"{s}_{m}") for s in ("b365", "pin") for m in MOMENTS)]
        if g:
            ajouter(f"etude_bet365_max_{f['debut'][:7]}.csv", CC, g)
        ajouter(FV, ["fixture", "n"], [{"fixture": fid, "n": len(g)}])
        if k % 20 == 0:
            print(k, f["debut"][:10], len(g), "lignes", round(time.time() - t0, 1), "s", flush=True)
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
                                "joueur": at.get("athlete", {}).get("displayName"), "ordre": k, **{c: nb(s[L.index(c)]) for c in ("MIN", "PTS", "REB", "AST", "3PT", "STL", "BLK")}})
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
