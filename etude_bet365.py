"""24 déc., 14 h 40 : PREMIER QUART, PREMIÈRE DEMIE, PREMIÈRE PÉRIODE (branche etude-sources, à part du bot). Demande de Jérémy.
Toute la saison 2026-27 NBA et NFL, puis LNH : les lignes qui ne sont PAS sur le match complet, chez bet365 et Pinnacle.
La clé vient des secrets et n'est jamais écrite. Coût : 1 requête comptée (markets) ; historical-odds est gratuit.

RÈGLES FIXÉES D'AVANCE (avant d'avoir vu les résultats). Moment « mise » : 14 h 01, ou 60 min avant si le match commence avant 15 h.
Pari : bet365 paie au moins le juste prix de Pinnacle (marge enlevée, même ligne, même période), 12 % d'avantage au plus, un pari par match, par
période et par type. Mesure principale : l'avantage qui reste contre la dernière cote de Pinnacle ; ensuite le rendement réel, avec les pointages par
quart d'ESPN. Octobre et novembre pour chercher, décembre pour vérifier, regardé une seule fois. Comparé aux mêmes paris sur le match complet.
On donne aussi la marge moyenne de bet365 par période. Une piste ne compte que si les deux périodes vont dans le même sens."""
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
FB, FV, FM = "etude_bet365_max_boites.csv", "etude_bet365_quarts_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("mise", "T30", "fin")
SITES = {"bet365": "b365", "pinnacle": "pin"}
COMPLET = ("", "result", "fulltime", "fulltime+overtime")
CC = ["sport", "fixture", "periode", "type", "joueur_id", "ligne", "issue"] + [f"{s}_{m}" for s in SITES.values() for m in MOMENTS]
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




FP, CV = "etude_bet365_quarts_pointages.csv", ["sport", "fixture", "debut", "dom", "vis", "etat", "b365", "pin", "deux", "periodes"]


def matchs():
    """Les matchs déjà listés par les études de ce matin : aucune requête comptée de plus."""
    nba = [("NBA", x["fixture"], x["debut"], x.get("dom"), x.get("vis")) for x in deja("etude_bet365_matchs.csv") if x.get("debut")]
    tous = [(x["sport"], x["fixture"], x["debut"], x["dom"], x["vis"]) for x in deja("etude_bet365_saison_vus.csv") if x.get("debut")]
    trie = lambda l: sorted({m[1]: m for m in l}.values(), key=lambda m: m[2], reverse=True)
    return trie(nba) + trie([m for m in tous if m[0] == "NFL"]) + trie([m for m in tous if m[0] == "LNH"])


def pointages():
    """Les points par quart ou par période, sur ESPN."""
    out = []
    for sp, ch, d1 in (("NBA", "basketball/nba", "2026-10-20"), ("NFL", "football/nfl", "2026-09-09"), ("LNH", "hockey/nhl", "2026-10-01")):
        j = datetime.fromisoformat(d1)
        while j.date() < datetime.now(ET).date():
            for essai in range(3):
                try:
                    r = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/{ch}/scoreboard", params={"dates": f"{j:%Y%m%d}", "limit": 200}, timeout=20)
                    evs = r.json().get("events", []) if r.status_code == 200 else None
                except (requests.RequestException, ValueError):
                    evs = None
                if evs is not None:
                    break
                time.sleep(4)
            for ev in evs or []:
                cp = ev["competitions"][0]
                if (cp.get("status") or {}).get("type", {}).get("completed"):
                    e = {c["homeAway"]: c for c in cp["competitors"]}
                    p = lambda k: "-".join(str(int(float(q.get("value", 0) or 0))) for q in e[k].get("linescores") or [])
                    out.append({"sport": sp, "espn": ev["id"], "debut": ev["date"], "dom": e["home"]["team"]["displayName"], "vis": e["away"]["team"]["displayName"],
                                "pd": e["home"].get("score"), "pv": e["away"].get("score"), "qd": p("home"), "qv": p("away")})
            j += timedelta(days=1)
            time.sleep(0.4)
        print("pointages", sp, sum(x["sport"] == sp for x in out), flush=True)
    vus = {}
    for x in out:
        vus[(x["sport"], x["espn"])] = x
    ajouter(FP, ["sport", "espn", "debut", "dom", "vis", "pd", "pv", "qd", "qv"], list(vus.values()))


def cotes():
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches, per = {}, {}
    for m in mk:
        p = str(m.get("period") or "").lower()
        per[p] = per.get(p, 0) + 1
        if p not in COMPLET:
            marches[str(m["marketId"])] = (p, str(m.get("marketType") or ""), m.get("handicap"),
                                           {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
    print("periodes", dict(sorted(per.items(), key=lambda k: -k[1])[:60]), flush=True)
    vus, a_lire = {x["fixture"] for x in deja(FV)}, matchs()
    print("matchs", len(a_lire), {s: sum(m[0] == s for m in a_lire) for s in ("NBA", "NFL", "LNH")}, flush=True)
    for k, (sp, fid, deb, dom, vis) in enumerate(a_lire):
        if fid in vus:
            continue
        if time.time() > FIN:
            print("temps ecoule", k, flush=True)
            break
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers=",".join(SITES))
        base = {"sport": sp, "fixture": fid, "debut": deb, "dom": dom, "vis": vis, "etat": c}
        if c != 200:
            print(sp, fid, "reponse", c, flush=True)
            ajouter(FV, CV, [base])
            time.sleep(6)
            continue
        debut = datetime.fromisoformat(deb).astimezone(ET)
        q = debut.replace(hour=14, minute=1, second=0, microsecond=0)
        lim = {"mise": q if debut - q >= timedelta(minutes=59) else debut - timedelta(minutes=60), "T30": debut - timedelta(minutes=30), "fin": debut}
        lignes, vu, pp = {}, {}, {}
        for site, b in ((d or {}).get("bookmakers") or {}).items():
            pre = SITES.get(site.split("+")[0])
            for mid, m in (b.get("markets") or {}).items() if pre else ():
                if str(mid) not in marches:
                    continue
                pr, ty, ligne, noms = marches[str(mid)]
                for oid, oc in (m.get("outcomes") or {}).items():
                    cle = (pr, ty, ligne, noms.get(str(oid), str(oid)))
                    for pid, hist in (oc.get("players") or {}).items():
                        vu[pre] = vu.get(pre, 0) + 1
                        pp[f"{pre}:{pr}:{ty}"] = pp.get(f"{pre}:{pr}:{ty}", 0) + 1
                        x = lignes.setdefault(cle + (pid,), {"sport": sp, "fixture": fid, "periode": pr, "type": ty, "ligne": ligne, "issue": cle[3], "joueur_id": pid})
                        for n, p in prix_a(hist, lim).items():
                            if p and (x.get(f"{pre}_{n}") is None or p < x[f"{pre}_{n}"]):
                                x[f"{pre}_{n}"] = p
        # lignes de match : tout (pour la marge) ; props de joueur : seulement si les deux sites les ont
        g = [x for x in lignes.values() if any(x.get(f"b365_{m}") for m in MOMENTS) and any(x.get(f"pin_{m}") for m in MOMENTS)]
        if g:
            ajouter(f"etude_bet365_quarts_{sp}_{deb[:7]}.csv", CC, g)
        ajouter(FV, CV, [{**base, **vu, "deux": len(g), "periodes": ";".join(f"{a}={n}" for a, n in sorted(pp.items()))}])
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
    fil = threading.Thread(target=sur, args=(pointages,), daemon=True)
    fil.start()
    sur(cotes)
    fil.join(timeout=20 * 60)
