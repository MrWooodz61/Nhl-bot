"""24 déc., 4 h 50 : À QUELLE HEURE MISER EN NBA ? (branche etude-sources, à part du bot). Demande de Jérémy : est-ce que l'avantage contre Pinnacle
est plus grand la veille qu'à 14 h ? Toute la saison NBA, bet365 et Pinnacle, points / rebonds / passes / tirs de 3, à chaque heure où le robot passe.
La clé vient des secrets et n'est jamais écrite. Coût : 1 requête comptée (markets) ; historical-odds est gratuit.

RÈGLES FIXÉES D'AVANCE. À chaque heure H : bet365 paie au moins le juste prix de Pinnacle à la MÊME heure, même ligne, 12 % d'avantage au plus, une prop
par joueur et par match. Mesure principale : l'avantage qui reste contre la dernière cote de Pinnacle avant le match (moins de hasard que les
résultats) ; ensuite le rendement réel. Octobre et novembre pour CHERCHER l'heure, décembre pour VÉRIFIER, regardé une seule fois.
On ne change l'heure que si elle fait mieux que 14 h dans les deux périodes. Joueur absent = remboursé.
« v » = la veille du match, « n2h » = 2 h du matin le jour du match."""
import csv, gc, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
ET = ZoneInfo("America/Toronto")
STATS = {"playertotals-points": "PTS", "playertotals-rebounds": "REB", "playertotals-assists": "AST", "playertotals-3pointers": "3PT"}
FB, FV, FM = "etude_bet365_max_boites.csv", "etude_bet365_heures_vus.csv", "etude_bet365_matchs.csv"
MOMENTS = ("v14h", "v18h30", "v20h", "v23h", "n2h", "8h", "11h", "14h", "17h", "18h30", "T60", "T30", "fin")
SITES = {"bet365": "b365", "pinnacle": "pin"}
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



UTILES = {f"{a}-{b}" for a in ("players", "playertotals") for b in ("points", "rebounds", "assists", "3pointers")}


def attendre():
    """La lecture hockey / NFL utilise la même clé (1 appel aux 5 s) : on attend qu'elle ait déposé ses fichiers."""
    for k in range(110):
        subprocess.run(["git", "fetch", "-q", "origin", "etude-sources"], check=False)
        r = subprocess.run(["git", "ls-tree", "--name-only", "FETCH_HEAD"], capture_output=True, text=True, check=False).stdout
        if "etude_bet365_saison_vus.csv" in r:
            print("place libre apres", k, "min", flush=True)
            return
        if k % 10 == 0:
            print("attente", k, "min", flush=True)
        time.sleep(60)
    print("on commence quand meme", flush=True)


def cotes():
    fin = time.time() + 80 * 60
    vus = {x["fixture"] for x in deja(FV)}
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c)
    marches = {str(m["marketId"]): (str(m.get("marketType")), m.get("handicap"), {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in m.get("outcomes", [])})
               for m in mk if str(m.get("period") or "").lower() in COMPLET and str(m.get("marketType")) in UTILES and m.get("playerProp")}
    fx = [f for f in deja(FM) if f["etat"] == "200"]
    print(len(marches), "marches,", len(fx), "matchs", flush=True)
    for k, f in enumerate(fx):
        fid = f["fixture"]
        if fid in vus:
            continue
        if time.time() > fin:
            print("temps ecoule, on reprendra", k, flush=True)
            break
        t0 = time.time()
        c, d = lire("historical-odds", fixtureId=fid, bookmakers=",".join(SITES))
        if c != 200:
            print(fid, "reponse", c, flush=True)
            time.sleep(6)
            continue
        debut = datetime.fromisoformat(f["debut"]).astimezone(ET)
        a = lambda h, m=1, j=0: (debut - timedelta(days=j)).replace(hour=h, minute=m, second=0, microsecond=0)
        lim = {"v14h": a(14, 1, 1), "v18h30": a(18, 31, 1), "v20h": a(20, 1, 1), "v23h": a(23, 1, 1), "n2h": a(2), "8h": a(8), "11h": a(11), "14h": a(14),
               "17h": a(17), "18h30": a(18, 31), "T60": debut - timedelta(minutes=60), "T30": debut - timedelta(minutes=30), "fin": debut}
        lim = {n: q if q <= debut else None for n, q in lim.items()}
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
                            if p and (x.get(f"{pre}_{n}") is None or p < x[f"{pre}_{n}"]):
                                x[f"{pre}_{n}"] = p
        g = [x for x in lignes.values() if len(x) > 5]
        if g:
            ajouter(f"etude_bet365_heures_{f['debut'][:7]}.csv", CC, g)
        ajouter(FV, ["fixture", "n"], [{"fixture": fid, "n": len(g)}])
        if k % 20 == 0:
            print(k, f["debut"][:10], len(g), "lignes", round(time.time() - t0, 1), "s", flush=True)
        del d, lignes
        gc.collect()
        time.sleep(max(0.5, 5.6 - (time.time() - t0)))


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    try:
        attendre()
        cotes()
    except Exception as err:
        print("arret", type(err).__name__, "ligne", err.__traceback__.tb_lineno, flush=True)
