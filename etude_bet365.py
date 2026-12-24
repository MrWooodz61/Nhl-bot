"""23 déc. : SONDE (branche etude-sources). Jusqu'où remontent les anciennes cotes OddsPapi, et a-t-on les props de Pinnacle ?
Ne touche ni à main, ni à l'app, ni à la bankroll. La clé vient des secrets GitHub et n'est jamais écrite.
Coût : 4 requêtes comptées (tournaments, markets, fixtures, participants). historical-odds et account sont gratuits."""
import collections, csv, json, os, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"
SITES = "bet365,pinnacle,draftkings"
N = collections.Counter()
LIGNES = []


def note(sujet, cle, valeur):
    LIGNES.append({"sujet": sujet, "cle": cle, "valeur": str(valeur)[:300]})
    print(sujet, "|", cle, "|", str(valeur)[:300])


def lire(chemin, **p):
    """(réponse ou None, taille). Une erreur est notée par son code seulement : jamais l'adresse, qui contient la clé."""
    for essai in range(3):
        N[chemin] += 1
        try:
            r = requests.get(f"{BASE}/{chemin}", params={**p, "apiKey": CLE}, timeout=120)
        except requests.RequestException as err:
            note("erreur", chemin, type(err).__name__)
            return None, 0
        if r.status_code == 429 and essai < 2 and chemin == "historical-odds":
            time.sleep(10)
            continue
        if r.status_code != 200:
            note("erreur", chemin, r.status_code)
            return None, 0
        return r.json(), len(r.content)
    return None, 0


def compte(moment):
    d, _ = lire("account")
    for s in (d or {}).get("subscriptions", []) if isinstance(d, dict) else []:
        note("quota " + moment, "utilisees / limite", f"{s.get('request_count')} / {s.get('request_limit')}")


def main():
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    et = ZoneInfo("America/Toronto")
    t = lambda x: datetime.fromisoformat(str(x).replace("Z", "+00:00")).astimezone(et)
    compte("avant")
    nom = lambda x: f"{x.get('tournamentSlug', '')} {x.get('tournamentName', '')}".lower()
    tn, _ = lire("tournaments", sportId=11)
    ligues = [x for x in tn or [] if "nba" in nom(x).split() or nom(x).startswith("nba")]
    for x in ligues[:12]:
        note("ligue", x.get("tournamentId"), nom(x))
    if not ligues:
        return
    lid = ligues[0]["tournamentId"]
    time.sleep(1.5)
    mk, _ = lire("markets")
    marches = {str(m["marketId"]): m for m in mk or []}
    time.sleep(1.5)
    fx, _ = lire("fixtures", tournamentId=lid, statusId=2)
    fx = sorted(fx or [], key=lambda f: str(f.get("startTime")))
    note("matchs finis", "nombre", len(fx))
    if not fx:
        return
    note("matchs finis", "premier", fx[0]["startTime"])
    note("matchs finis", "dernier", fx[-1]["startTime"])
    par_mois = collections.Counter(str(f["startTime"])[:7] for f in fx)
    note("matchs finis", "par mois", dict(sorted(par_mois.items())))
    time.sleep(1.5)
    pa, _ = lire("participants", sportId=11)
    pa = pa if isinstance(pa, dict) else {}
    note("noms", "nombre", len(pa))
    # un match par mois offert, plus les deux derniers
    choix, vus = [], set()
    for f in fx:
        m = str(f["startTime"])[:7]
        if m not in vus:
            vus.add(m)
            choix.append(f)
    choix = (choix + fx[-2:])[-12:]
    for f in choix:
        time.sleep(6)
        d, taille = lire("historical-odds", fixtureId=f["fixtureId"], bookmakers=SITES)
        titre = f"{str(f['startTime'])[:16]} {f.get('participant2Name')} @ {f.get('participant1Name')}"
        if d is None:
            continue
        note(titre, "taille Ko", taille // 1024)
        debut, ids = t(f["startTime"]), set()
        for site, b in (d.get("bookmakers") or {}).items():
            props, equipe, prem, dern = collections.defaultdict(lambda: collections.defaultdict(set)), set(), None, None
            avant30 = 0
            for mid, mk_ in (b.get("markets") or {}).items():
                info = marches.get(str(mid), {})
                noms = {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in info.get("outcomes", [])}
                if not info.get("playerProp"):
                    equipe.add(str(info.get("marketType")))
                for oid, oc in (mk_.get("outcomes") or {}).items():
                    for pid, hist in (oc.get("players") or {}).items():
                        q = [h["createdAt"] for h in hist or [] if h.get("createdAt")]
                        if q:
                            prem, dern = min([prem] * bool(prem) + q), max([dern] * bool(dern) + q)
                        if info.get("playerProp"):
                            ids.add(str(pid))
                            props[str(info.get("marketType"))][(pid, info.get("handicap"))].add(noms.get(str(oid)))
                            avant30 += any((debut - t(x)).total_seconds() > 1800 for x in q)
            note(titre, f"{site} : marches d'equipe", len(equipe))
            note(titre, f"{site} : premier / dernier prix", f"{prem} / {dern}")
            note(titre, f"{site} : issues de props avec un prix 30 min avant", avant30)
            for ty in ("points", "rebounds", "assists", "3pointers"):
                for forme in ("playertotals", "players"):
                    x = props.get(f"{forme}-{ty}")
                    if x:
                        deux = sum({"Over", "Under"} <= s for s in x.values())
                        note(titre, f"{site} : {forme}-{ty}", f"{len({k[0] for k in x})} joueurs, {len(x)} lignes, {deux} avec plus ET moins")
            autres = sorted(set(props) - {f"{a}-{c}" for a in ("playertotals", "players") for c in ("points", "rebounds", "assists", "3pointers")})
            note(titre, f"{site} : autres props", ", ".join(autres))
        if not d.get("bookmakers"):
            note(titre, "aucun site", "")
        note(titre, "noms de joueurs trouvés", f"{sum(i in pa for i in ids)} / {len(ids)} ex. {[pa.get(i) for i in list(ids)[:4]]}")
    compte("apres")
    note("appels", "total", dict(N))


try:
    main()
except Exception as err:      # on garde ce qui est déjà lu ; le type seulement, jamais une adresse avec la clé
    note("erreur", "arret", f"{type(err).__name__} ligne {err.__traceback__.tb_next.tb_lineno if err.__traceback__.tb_next else '?'}")
finally:
    with open("etude_bet365_sonde.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ["sujet", "cle", "valeur"])
        w.writeheader()
        w.writerows(LIGNES)
