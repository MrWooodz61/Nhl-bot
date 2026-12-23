"""22 déc. : TEST À PART (branche etude-sources). Lit une fois ce que bet365 envoie comme props par OddsPapi, avant tous
nos filtres. Ne touche ni à main, ni à l'app, ni à la bankroll. La clé vient des secrets GitHub et n'est jamais écrite."""
import collections, csv, os, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"
LIGUES = {"NBA": (11, "nba"), "LNH": (15, "nhl")}
N = 0


def lire(chemin, **p):
    global N
    for essai in range(2):
        N += 1
        try:
            r = requests.get(f"{BASE}/{chemin}", params={**p, "apiKey": CLE}, timeout=90)
        except requests.RequestException as err:      # l'erreur contient l'adresse avec la clé : on ne montre que son type
            sys.exit(f"{chemin} : {type(err).__name__}")
        if r.status_code == 429 and essai == 0:
            time.sleep(3)
            continue
        if r.status_code != 200:
            sys.exit(f"{chemin} : erreur {r.status_code}")
        return r.json()


def lignes_props(evts, marches, matchs, sport):
    out = []
    for ev in evts:
        m = matchs.get(str(ev.get("fixtureId")), {})
        for b in (ev.get("bookmakerOdds") or {}).values():
            for mid, mk in (b.get("markets") or {}).items():
                info = marches.get(str(mid), {})
                noms = {str(o.get("outcomeId")): o.get("outcomeName") for o in info.get("outcomes", [])}
                for oid, oc in (mk.get("outcomes") or {}).items():
                    for pid, pl in (oc.get("players") or {}).items():
                        if info and not (info.get("playerProp") or pl.get("playerName") or str(pid) != "0"):
                            continue
                        out.append({"sport": sport, "match": f"{m.get('participant2Name')} @ {m.get('participant1Name')}",
                                    "debut": m.get("startTime"), "marche_id": mid, "type": info.get("marketType"),
                                    "nom": info.get("marketName"), "periode": info.get("period"), "ligne": info.get("handicap"),
                                    "prop": info.get("playerProp"), "issue": noms.get(str(oid)), "etiquette": pl.get("bookmakerOutcomeId"),
                                    "joueur": pl.get("playerName"), "prix": pl.get("price"), "actif": pl.get("active"),
                                    "marche_actif": mk.get("marketActive"), "suspendu": b.get("suspended"),
                                    "change": pl.get("changedAt")})
    return out


def main():
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    sports = [s for s in os.environ.get("SPORTS_ETUDE", "NBA,LNH").split(",") if s in LIGUES]
    marches = {str(m["marketId"]): m for m in lire("markets")}
    tout = []
    for sport in sports:
        sid, mot = LIGUES[sport]
        time.sleep(1.5)
        nom = lambda t: f"{t.get('tournamentSlug', '')} {t.get('tournamentName', '')}".lower()
        ligues = [t for t in lire("tournaments", sportId=sid)
                  if mot in nom(t).split() or nom(t).startswith(mot) or f" {mot}" in nom(t)]      # comme dans l'app
        if not ligues:
            sys.exit(f"{sport} : ligue introuvable")
        lid = ligues[0]["tournamentId"]
        time.sleep(1.5)
        matchs = {str(f["fixtureId"]): f for f in lire("fixtures", tournamentId=lid, statusId=0)}
        time.sleep(1.5)
        d = lire("odds-by-tournaments", tournamentIds=lid, bookmakers="bet365")
        tout += lignes_props(d if isinstance(d, list) else d.get("data", [d]), marches, matchs, sport)
    lu = datetime.now(ZoneInfo("America/Toronto")).isoformat(timespec="seconds")
    with open("etude_bet365.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["lu_le"] + (list(tout[0]) if tout else ["vide"]))
        w.writeheader()
        w.writerows({"lu_le": lu, **x} for x in tout)
    for k, n in collections.Counter((x["sport"], x["type"], x["periode"], "N+" if str(x["issue"]).endswith("+") else x["issue"])
                                    for x in tout).most_common(80):
        print(n, k)
    print("requetes", N, "lignes", len(tout))


if __name__ == "__main__":
    main()
