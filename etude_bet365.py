"""24 déc., 6 h 40 : LES COTES DE LA SAISON PASSÉE EXISTENT-ELLES ? (branche etude-sources, à part du bot). Demande de Jérémy.
Liste les matchs de 2025-26 (LNH, NBA, NFL) et regarde les anciennes cotes de quelques matchs par sport. La clé vient des secrets et n'est jamais écrite.
Coût : 3 à 4 requêtes comptées (les listes) ; « historical-odds » est gratuit."""
import csv, os, sys, time
from collections import Counter
import requests

CLE = os.environ.get("ODDSPAPI_KEY", "").strip()
BASE = "https://api.oddspapi.io/v4"


def lire(chemin, essais=5, **p):
    for _ in range(essais):
        try:
            r = requests.get(f"{BASE}/{chemin}", params={**p, "apiKey": CLE}, timeout=90)
        except requests.RequestException as err:
            print(chemin, type(err).__name__, flush=True)
            time.sleep(8)
            continue
        if r.status_code == 429:
            print(chemin, "429", flush=True)
            time.sleep(13)
            continue
        return r.status_code, (r.json() if r.status_code == 200 else r.text[:250].replace(CLE, "***"))
    return 429, None


def main():
    c, mk = lire("markets")
    types = {str(m["marketId"]): str(m.get("marketType")) for m in mk} if c == 200 else {}
    out = []
    for sp, lid, de, a in (("LNH", 234, "2025-10-01T00:00:00Z", "2026-07-01T00:00:00Z"), ("NBA", 132, "2025-10-01T00:00:00Z", "2026-07-01T00:00:00Z"),
                           ("NFL", 31, "2025-09-01T00:00:00Z", "2026-02-20T00:00:00Z")):
        time.sleep(7)
        c, fx = lire("fixtures", tournamentId=lid, statusId=2, **{"from": de, "to": a})
        l = sorted([f for f in fx if f.get("startTime")], key=lambda f: f["startTime"]) if c == 200 and isinstance(fx, list) else []
        print(sp, "liste", c, len(l), (l[0]["startTime"], l[-1]["startTime"]) if l else fx if c != 200 else "", flush=True)
        for f in [l[int(k * (len(l) - 1))] for k in (0, .15, .3, .45, .6, .75, .9, 1)] if l else []:
            time.sleep(7)
            c, d = lire("historical-odds", fixtureId=f["fixtureId"], bookmakers="bet365,pinnacle,draftkings")
            n = Counter()
            for site, b in (((d or {}).get("bookmakers") or {}).items() if c == 200 else ()):
                for mid, m in (b.get("markets") or {}).items():
                    n[(site, types.get(str(mid), "?"))] += sum(len(oc.get("players") or {}) for oc in (m.get("outcomes") or {}).values())
            tot = Counter()
            for (s, _), k in n.items():
                tot[s] += k
            print(sp, f["startTime"][:10], c, dict(tot), "" if c == 200 else d, flush=True)
            out += [[sp, f["fixtureId"], f["startTime"], c, s, ty, k] for (s, ty), k in n.items()] or [[sp, f["fixtureId"], f["startTime"], c, "", "", 0]]
    with open("etude_bet365_passe.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["sport", "fixture", "debut", "etat", "site", "type", "n"])
        w.writerows(out)


if __name__ == "__main__":
    main() if CLE else sys.exit("pas de cle")
