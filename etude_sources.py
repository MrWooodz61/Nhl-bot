"""Étude (21 déc.) : récupère des données pour TESTER de nouvelles sources. Ne touche pas au bot ni à la bankroll.
LNH : temps de jeu total et en avantage numérique de chaque joueur, chaque match (NHL : boxscore, play-by-play, shifts).
NBA : partants (cinq de départ) et stats de chaque joueur, chaque match (ESPN).
Écrit etude_lnh.csv et etude_nba.csv ; le workflow les sauvegarde sur la branche etude-sources."""
import io, subprocess, sys, time
import numpy as np, pandas as pd, requests

S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"


def get(url, essais=3):
    for k in range(essais):
        try:
            r = S.get(url, timeout=30)
            if r.status_code == 200:
                return r.json()
        except Exception:
            pass
        time.sleep(1 + 2 * k)
    return None


def donnees(f):
    return pd.read_csv(io.StringIO(subprocess.check_output(["git", "show", f"origin/donnees:{f}"]).decode()))


def sec(t):
    if not t or ":" not in str(t):
        return 0
    m, s = str(t).split(":")[:2]
    return int(m) * 60 + int(s)


def compagnons(pbp, sh, equipe, p1=False):
    """22 déc. (trios) : à 5 contre 5 (situation 1551, périodes 1-3 ; p1 = 1re période seulement), secondes de chaque
    joueur et secondes partagées avec ses coéquipiers. {id: (secondes, [(id coéquipier, secondes), ...] 6 premiers)}"""
    fin = 1200 if p1 else 3600
    cinq = np.zeros(3600, dtype=bool)
    jeux_ = sorted(pbp.get("plays", []), key=lambda p: p.get("sortOrder", 0))
    for a, b in zip(jeux_, jeux_[1:] + [None]):
        per = a.get("periodDescriptor", {}).get("number", 0)
        if not 1 <= per <= 3 or str(a.get("situationCode")) != "1551":
            continue
        t0 = (per - 1) * 1200 + sec(a.get("timeInPeriod"))
        meme = b is not None and b.get("periodDescriptor", {}).get("number", 0) == per
        cinq[t0:((per - 1) * 1200 + sec(b.get("timeInPeriod"))) if meme else per * 1200] = True
    cinq[fin:] = False
    glace = {}
    for x in sh.get("data", []):
        if x.get("typeCode") != 517 or not 1 <= (x.get("period") or 0) <= 3 or x.get("teamAbbrev") != equipe:
            continue
        base = (x["period"] - 1) * 1200
        glace.setdefault(x["playerId"], np.zeros(3600, dtype=bool))[base + sec(x.get("startTime")):base + sec(x.get("endTime"))] = True
    if not glace:
        return {}
    ids = list(glace); m = np.array([glace[i] & cinq for i in ids]).astype(np.int32); c = m @ m.T
    return {i: (int(c[k, k]), sorted(((ids[j], int(c[k, j])) for j in range(len(ids)) if j != k and c[k, j] > 0),
                                     key=lambda z: -z[1])[:10]) for k, i in enumerate(ids)}


def lnh():
    jeux = donnees("cache_saison_lnh.csv")
    lignes = []
    for n, (jour, gid) in enumerate(zip(jeux["date"], jeux["id"])):
        box, pbp = get(f"https://api-web.nhle.com/v1/gamecenter/{gid}/boxscore"), get(f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play")
        sh = get(f"https://api.nhle.com/stats/rest/en/shiftcharts?cayenneExp=gameId={gid}")
        if not box or not pbp or not sh:
            print("manque", gid); continue
        dom, vis = box["homeTeam"]["abbrev"], box["awayTeam"]["abbrev"]
        # intervalles d'avantage numérique (périodes 1-3), en secondes de match
        jeux_ = sorted(pbp.get("plays", []), key=lambda p: p.get("sortOrder", 0))
        av = {dom: [], vis: []}
        for a, b in zip(jeux_, jeux_[1:] + [None]):
            per = a.get("periodDescriptor", {}).get("number", 0)
            if per > 3:
                continue
            t0 = (per - 1) * 1200 + sec(a.get("timeInPeriod"))
            if b is not None and b.get("periodDescriptor", {}).get("number", 0) == per:
                t1 = (per - 1) * 1200 + sec(b.get("timeInPeriod"))
            else:
                t1 = per * 1200
            c = str(a.get("situationCode") or "")
            if len(c) != 4 or t1 <= t0 or c[0] != "1" or c[3] != "1":
                continue
            ga, gd = int(c[1]), int(c[2])
            if gd > ga:
                av[dom].append((t0, t1))
            elif ga > gd:
                av[vis].append((t0, t1))
        pp = {}
        for s in sh.get("data", []):
            if s.get("typeCode") != 517 or not s.get("period") or s["period"] > 3:
                continue
            base = (s["period"] - 1) * 1200
            a, b = base + sec(s.get("startTime")), base + sec(s.get("endTime"))
            tot = sum(max(0, min(b, y) - max(a, x)) for x, y in av.get(s.get("teamAbbrev"), []))
            pp[s["playerId"]] = pp.get(s["playerId"], 0) + tot
        pp_eq = {t: sum(y - x for x, y in v) for t, v in av.items()}
        for cote, eq in (("homeTeam", dom), ("awayTeam", vis)):
            st = box.get("playerByGameStats", {}).get(cote, {})
            tout, prem = compagnons(pbp, sh, eq), compagnons(pbp, sh, eq, True)
            txt = lambda d, i: ";".join(f"{a}:{b}" for a, b in d.get(i, (0, []))[1])
            for grp in ("forwards", "defense"):
                for p in st.get(grp, []):
                    lignes.append(dict(date=jour, game=gid, equipe=eq, id=p["playerId"], nom=p.get("name", {}).get("default"),
                                       pos=grp[0].upper(), toi=sec(p.get("toi")), pp=pp.get(p["playerId"], 0),
                                       pp_equipe=pp_eq.get(eq, 0), buts=p.get("goals", 0), pts=p.get("points", 0),
                                       tirs=p.get("sog", 0), toi5=tout.get(p["playerId"], (0, []))[0],
                                       avec=txt(tout, p["playerId"]), avec_p1=txt(prem, p["playerId"])))
        if n % 50 == 0:
            print("LNH", n, "/", len(jeux), flush=True)
        time.sleep(0.1)
    pd.DataFrame(lignes).to_csv("etude_lnh.csv", index=False)
    print("LNH lignes :", len(lignes))


def nba():
    ids = sorted(donnees("cache_joueurs_nba.csv")["match_id"].unique())
    lignes = []
    for n, mid in enumerate(ids):
        j = get(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={mid}")
        if not j:
            print("manque", mid); continue
        date = (j.get("header", {}).get("competitions") or [{}])[0].get("date", "")[:10]
        for eq in j.get("boxscore", {}).get("players", []):
            ab = eq.get("team", {}).get("abbreviation")
            for bloc in eq.get("statistics", []):
                noms = bloc.get("keys") or bloc.get("labels") or []
                for a in bloc.get("athletes", []):
                    v = dict(zip(noms, a.get("stats", [])))
                    def num(*k):
                        for x in k:
                            if x in v:
                                try:
                                    return float(str(v[x]).split("-")[0])
                                except ValueError:
                                    return 0.0
                        return 0.0
                    lignes.append(dict(match_id=mid, date=date, equipe=ab, joueur=a.get("athlete", {}).get("displayName"),
                                       partant=bool(a.get("starter")), dnp=bool(a.get("didNotPlay")),
                                       MIN=num("minutes", "MIN"), PTS=num("points", "PTS"),
                                       REB=num("rebounds", "REB"), AST=num("assists", "AST"),
                                       TPM=num("threePointFieldGoalsMade-threePointFieldGoalsAttempted", "3PT")))
        if n % 50 == 0:
            print("NBA", n, "/", len(ids), flush=True)
        time.sleep(0.1)
    pd.DataFrame(lignes).to_csv("etude_nba.csv", index=False)
    print("NBA lignes :", len(lignes))


if __name__ == "__main__":
    for f in sys.argv[1:] or ["lnh"]:
        {"lnh": lnh, "nba": nba}[f]()
