"""A3 — NFL : faut-il 100 % marché ? Vainqueur, écart et total, plancher sigma estimé SANS données futures.
Plancher sigma de la saison s = écart-type des résidus hors échantillon des saisons < s (depuis 2006).
Usage : python -I a3_nfl_marche.py games.csv"""
import sys, numpy as np, pandas as pd
from math import erf, sqrt, log, exp
g = pd.read_csv(sys.argv[1]); g = g[(g.game_type == "REG") & g.result.notna() & (g.season >= 2006)].copy()
phi = lambda z: 0.5 * (1 + erf(z / sqrt(2)))
pml = lambda c: -c / (-c + 100) if c < 0 else 100 / (c + 100)
def melanger(pm, pmod, w):                       # copie de equipes.melanger
    lg = lambda p: log(p / (1 - p))
    pm = min(.98, max(.02, pm)); pmod = min(pm + .2, .98, max(pm - .2, .02, pmod))
    return 1 / (1 + exp(-((1 - w) * lg(pm) + w * lg(pmod))))
rows, resid = [], {}                             # resid[saison] = résidus hors échantillon de cette saison
for s, gs in g.groupby("season"):
    prev = [r for t, v in resid.items() if t < s for r in v]
    plancher = float(np.std(prev)) if len(prev) > 200 else None
    resid[s] = []
    eq = sorted(set(gs.home_team) | set(gs.away_team)); ix = {e: i for i, e in enumerate(eq)}
    for wk in sorted(gs.week.unique()):
        av, cur = gs[gs.week < wk], gs[gs.week == wk]
        if len(av) < 16: continue
        X = np.zeros((len(av), len(eq) + 1))
        for k, (h, a, loc) in enumerate(zip(av.home_team, av.away_team, av.location)):
            X[k, ix[h]], X[k, ix[a]], X[k, -1] = 1, -1, 0 if loc == "Neutral" else 1
        y = av.result.values.astype(float); P = np.eye(X.shape[1]) * 4.0; P[-1, -1] = 0
        b = np.linalg.solve(X.T @ X + P, X.T @ y); sig_code = float(np.std(y - X @ b)) or 13.5
        tot = (av.home_score + av.away_score).astype(float); moy = tot.mean() / 2
        sd_tot = max(9.0, float(tot.std()) * 0.9)
        def att_def(e):
            pour = list(av.loc[av.home_team == e, "home_score"]) + list(av.loc[av.away_team == e, "away_score"])
            contre = list(av.loc[av.home_team == e, "away_score"]) + list(av.loc[av.away_team == e, "home_score"])
            n = len(pour); return (sum(pour) + 4 * moy) / ((n + 4) * moy), (sum(contre) + 4 * moy) / ((n + 4) * moy)
        for r in cur.itertuples():
            m = b[ix[r.home_team]] - b[ix[r.away_team]] + (0 if r.location == "Neutral" else b[-1])
            resid[s].append(r.result - m)
            if s < 2012 or plancher is None: continue
            sig = max(sig_code, plancher)
            (ad, dd), (av_, dv) = att_def(r.home_team), att_def(r.away_team)
            t_att = moy * (ad * dv + av_ * dd)
            base = dict(season=s, wk=wk, sig=sig, plancher=plancher)
            if pd.notna(r.home_moneyline) and pd.notna(r.away_moneyline) and r.result != 0:
                ph, pa = pml(r.home_moneyline), pml(r.away_moneyline)
                rows.append(dict(base, marche="vainqueur", y=float(r.result > 0), pm=ph / (ph + pa),
                                 pmod=phi(m / sig), pmod_code=phi(m / sig_code), cote_fav=min(r.home_moneyline, r.away_moneyline),
                                 dom_fav=ph > pa))
            if pd.notna(r.spread_line) and pd.notna(r.home_spread_odds) and r.result != r.spread_line:
                ph, pa = pml(r.home_spread_odds), pml(r.away_spread_odds)
                rows.append(dict(base, marche="écart", y=float(r.result > r.spread_line), pm=ph / (ph + pa),
                                 pmod=phi((m - r.spread_line) / sig), pmod_code=phi((m - r.spread_line) / sig_code),
                                 cote_fav=np.nan, dom_fav=r.spread_line > 0))
            if pd.notna(r.total_line) and pd.notna(r.over_odds) and r.total != r.total_line:
                po, pu = pml(r.over_odds), pml(r.under_odds)
                pmo = 1 - phi((r.total_line - t_att) / sd_tot)
                rows.append(dict(base, marche="total", y=float(r.total > r.total_line), pm=po / (po + pu),
                                 pmod=pmo, pmod_code=pmo, cote_fav=np.nan, dom_fav=np.nan))
d = pd.DataFrame(rows)
ll = lambda y, p: -(y * np.log(p) + (1 - y) * np.log(1 - p))
W = [0, .10, .15, .25]
for w in W: d[f"p{int(w*100)}"] = [melanger(a, c, w) for a, c in zip(d.pm, d.pmod)]
d["p25_code"] = [melanger(a, c, .25) for a, c in zip(d.pm, d.pmod_code)]
rng = np.random.default_rng(11)
def ic(val, cle, n=4000):
    u = np.unique(cle); grp = [np.where(cle == k)[0] for k in u]
    S = np.array([val[i].sum() for i in grp]); N = np.array([len(i) for i in grp]); t = []
    for _ in range(n):
        k = rng.integers(0, len(u), len(u)); t.append(S[k].sum() / N[k].sum())
    return np.percentile(t, [2.5, 97.5])
pl = d.groupby("season").plancher.first()
print("[1] Plancher sigma par saison (résidus hors échantillon des saisons précédentes seulement) :")
print("   " + "  ".join(f"{s}:{v:.2f}" for s, v in pl.items()))
for mk, dm in d.groupby("marche", sort=False):
    b0 = ll(dm.y, dm.p0).values
    print(f"\n=== {mk} : {len(dm)} matchs — 100 % marché log loss {b0.mean():.5f}, Brier {((dm.y-dm.p0)**2).mean():.5f} ===")
    for w in W[1:]:
        dl = ll(dm.y, dm[f"p{int(w*100)}"]).values - b0
        lo1, hi1 = ic(dl, (dm.season.astype(str) + "-" + dm.wk.astype(str)).values)
        lo2, hi2 = ic(dl, dm.season.values)
        print(f"  {100-int(w*100)}/{int(w*100)} : Δ {dl.mean():+.5f}  semaine [{lo1:+.5f} ; {hi1:+.5f}]  saison [{lo2:+.5f} ; {hi2:+.5f}]")
    if mk == "vainqueur":
        dl = ll(dm.y, dm.p25_code).values - b0
        print(f"  75/25 avec le sigma du code (avant plancher) : Δ {dl.mean():+.5f}")
    print("  [7] par saison, Δ à 15 % / 25 % :")
    print("   " + " | ".join(f"{s} {(ll(x.y,x.p15)-ll(x.y,x.p0)).mean():+.4f}/{(ll(x.y,x.p25)-ll(x.y,x.p0)).mean():+.4f}"
                             for s, x in dm.groupby("season")))
    if mk != "total":
        for lab, x in (("domicile favori", dm[dm.dom_fav == True]), ("visiteur favori", dm[dm.dom_fav == False])):
            print(f"  [7] {lab} ({len(x)}) : Δ 15 % {(ll(x.y,x.p15)-ll(x.y,x.p0)).mean():+.5f}  25 % {(ll(x.y,x.p25)-ll(x.y,x.p0)).mean():+.5f}")
    if mk == "vainqueur":
        cat = pd.cut(dm.pm.where(dm.pm >= .5, 1 - dm.pm), [.5, .6, .7, .8, 1], include_lowest=True)
        for c, x in dm.groupby(cat, observed=True):
            print(f"  [7] favori à {c} ({len(x)}) : Δ 15 % {(ll(x.y,x.p15)-ll(x.y,x.p0)).mean():+.5f}  25 % {(ll(x.y,x.p25)-ll(x.y,x.p0)).mean():+.5f}")
