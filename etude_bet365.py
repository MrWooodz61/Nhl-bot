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


HEURES = {"17h05": "17:05:00", "17h41": "17:41:08", "18h05": "18:05:23", "fin": "23:59:59"}


def main():
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    et = ZoneInfo("America/Toronto")
    t = lambda x: datetime.fromisoformat(str(x).replace("Z", "+00:00")).astimezone(et)
    marches = {str(m["marketId"]): m for m in lire("markets")}
    out = []
    for sport, maxi in (("NBA", 5), ("LNH", 3)):
        sid, mot = LIGUES[sport]
        time.sleep(1.5)
        nom = lambda x: f"{x.get('tournamentSlug', '')} {x.get('tournamentName', '')}".lower()
        lid = next(x["tournamentId"] for x in lire("tournaments", sportId=sid)
                   if mot in nom(x).split() or nom(x).startswith(mot) or f" {mot}" in nom(x))
        time.sleep(1.5)
        # « from » est un mot réservé en Python
        fx = lire("fixtures", **{"tournamentId": lid, "statusId": 2, "from": "2026-12-21T12:00:00Z"})
        fx = sorted(fx, key=lambda f: str(f.get("startTime")), reverse=True)
        print(sport, len(fx), "matchs finis")
        for f in fx[:maxi]:
            time.sleep(4)
            d = lire("historical-odds", fixtureId=f["fixtureId"], bookmakers="bet365")
            debut = t(f["startTime"])
            for mid, mk in (((d.get("bookmakers") or {}).get("bet365") or {}).get("markets") or {}).items():
                info = marches.get(str(mid), {})
                noms = {str(o.get("outcomeId")): o.get("outcomeName") for o in info.get("outcomes", [])}
                for oid, oc in (mk.get("outcomes") or {}).items():
                    for pid, hist in (oc.get("players") or {}).items():
                        if info and not info.get("playerProp"):
                            continue
                        hist = sorted((h for h in hist if h.get("createdAt")), key=lambda h: h["createdAt"])
                        if not hist:
                            continue
                        r = {"sport": sport, "match": f"{f.get('participant2Name')} @ {f.get('participant1Name')}",
                             "debut": debut.isoformat(), "marche_id": mid, "type": info.get("marketType"), "periode": info.get("period"),
                             "ligne": info.get("handicap"), "issue": noms.get(str(oid)), "joueur_id": pid,
                             "premier": t(hist[0]["createdAt"]).isoformat(timespec="seconds"), "n": len(hist)}
                        for k, h in HEURES.items():
                            av = [x for x in hist if t(x["createdAt"]) <= datetime.fromisoformat(f"{debut.date()}T{h}").replace(tzinfo=et)]
                            r[f"prix_{k}"] = av[-1].get("price") if av else None
                            r[f"actif_{k}"] = av[-1].get("active") if av else None
                            r[f"change_{k}"] = t(av[-1]["createdAt"]).isoformat(timespec="seconds") if av else None
                        r["suite"] = " ".join(f"{t(x['createdAt']):%d-%H:%M:%S}={x.get('price')}{'' if x.get('active') is not False else 'X'}"
                                              for x in hist[-25:]) if "3pointers" in str(info.get("marketType")) else ""
                        out.append(r)
    with open("etude_bet365_histo.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, list(out[0]) if out else ["vide"])
        w.writeheader()
        w.writerows(out)
    print("requetes", N, "lignes", len(out))


if __name__ == "__main__":
    main()
