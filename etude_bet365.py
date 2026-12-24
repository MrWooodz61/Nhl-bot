"""24 déc., 5 h 10 : une lecture en direct des props NBA du 25 décembre (branche etude-sources, à part du bot). Demande de Jérémy : comparer tout de suite
les cotes reçues avec son app bet365. La clé vient des secrets et n'est jamais écrite. Coût : 2 requêtes comptées (markets, 1 lecture des deux
sites ensemble ; 3 si le site refuse deux noms à la fois). Vérifie aussi si bet365 et Pinnacle peuvent venir dans la même réponse."""
import csv, os, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"
COMPLET = ("", "result", "fulltime", "fulltime+overtime")


def lire(chemin, **p):
    for essai in range(3):
        try:
            r = requests.get(f"{BASE}/{chemin}", params={**p, "apiKey": CLE}, timeout=120)
        except requests.RequestException as err:
            print(chemin, type(err).__name__, flush=True)
            time.sleep(8)
            continue
        if r.status_code == 429:
            print(chemin, "429", r.text[:120].replace(CLE, "***"), flush=True)
            time.sleep(10)
            continue
        return r.status_code, (r.json() if r.status_code == 200 else r.text[:200].replace(CLE, "***"))
    return 429, None


def main():
    c, mk = lire("markets")
    if c != 200:
        return print("markets", c, mk)
    mar = {str(m["marketId"]): m for m in mk}
    lu = datetime.now(ZoneInfo("America/Toronto")).isoformat(timespec="seconds")
    c, d = lire("odds-by-tournaments", tournamentIds=132, bookmakers="bet365,pinnacle")
    print("ensemble", c, "" if c == 200 else d, flush=True)
    lots = [d] if c == 200 else []
    sites = {s for x in lots for ev in (x if isinstance(x, list) else x.get("data", [])) for s in (ev.get("bookmakerOdds") or {})}
    print("sites", sites, flush=True)
    for s in ("bet365", "pinnacle"):
        if not any(k.startswith(s) for k in sites):
            time.sleep(6)
            c, x = lire("odds-by-tournaments", tournamentIds=132, bookmakers=s)
            print(s, c, flush=True)
            if c == 200:
                lots.append(x)
    out = []
    for x in lots:
        for ev in (x if isinstance(x, list) else x.get("data", [])):
            for site, b in (ev.get("bookmakerOdds") or {}).items():
                for mid, m in (b.get("markets") or {}).items():
                    i = mar.get(str(mid), {})
                    if str(i.get("period") or "").lower() not in COMPLET:
                        continue
                    noms = {str(o.get("outcomeId")): str(o.get("outcomeName")) for o in i.get("outcomes", [])}
                    for oid, oc in (m.get("outcomes") or {}).items():
                        for pid, pl in (oc.get("players") or {}).items():
                            if pl.get("price"):
                                out.append([lu, ev.get("fixtureId"), site, i.get("marketType"), i.get("handicap"), noms.get(str(oid), oid), pid, pl.get("playerName"),
                                            pl.get("price"), pl.get("active"), m.get("marketActive"), b.get("suspended"), pl.get("changedAt") or pl.get("updatedAt"), i.get("playerProp")])
    with open("etude_bet365_direct.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow("lu_le,fixture,site,type,ligne,issue,joueur_id,joueur,prix,actif,marche_actif,suspendu,change,prop".split(","))
        w.writerows(out)
    print(len(out), "cotes", {s: sum(r[2] == s for r in out) for s in {r[2] for r in out}}, flush=True)


if __name__ == "__main__":
    if not CLE:
        sys.exit("Secret ODDSPAPI_KEY absent")
    main()
