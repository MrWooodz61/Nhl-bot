"""Contre-vérification du test des poids NFL (audit_a1). Mêmes données, mêmes règles, plus de contrôles.
Usage : python -I a2_contre_verif.py games.csv"""
import sys, numpy as np, pandas as pd
from math import erf, sqrt, log, exp
g = pd.read_csv(sys.argv[1])
g = g[(g.game_type == "REG") & g.home_moneyline.notna() & g.away_moneyline.notna() & g.result.notna() & (g.season >= 2012)].copy()
phi = lambda z: 0.5 * (1 + erf(z / sqrt(2)))
pml = lambda c: -c / (-c + 100) if c < 0 else 100 / (c + 100)
dec = lambda c: 1 + 100 / -c if c < 0 else 1 + c / 100
def melanger(pm, pmod, w):                      # copie exacte de equipes.melanger (branche)
    lg = lambda p: log(p / (1 - p))
    pm = min(0.98, max(0.02, pm)); pmod = min(pm + 0.2, 0.98, max(pm - 0.2, 0.02, pmod))
    return 1 / (1 + exp(-((1 - w) * lg(pm) + w * lg(pmod))))
def unites(p, c):                               # copie exacte de ui.unites
    d = dec(c); f = (p * d - 1) / (d - 1)
    if p * d - 1 > 0.12: return 0.5
    plafond = 1.0 if p * d - 1 > 0.08 else 3.0
    return float(min(plafond, max(0.5, round(f / 4 * 100 * 2) / 2)))
rows, fuite = [], 0
for s, gs in g.groupby("season"):
    eq = sorted(set(gs.home_team) | set(gs.away_team)); ix = {e: i for i, e in enumerate(eq)}
    for wk in sorted(gs.week.unique()):
        av, cur = gs[gs.week < wk], gs[gs.week == wk]
        fuite += int((pd.to_datetime(av.gameday).max() >= pd.to_datetime(cur.gameday).min()) if len(av) else 0)
        if len(av) < 16: continue
        X = np.zeros((len(av), len(eq) + 1))
        for k, (h, a, loc) in enumerate(zip(av.home_team, av.away_team, av.location)):
            X[k, ix[h]], X[k, ix[a]], X[k, -1] = 1, -1, 0 if loc == "Neutral" else 1
        y = av.result.values.astype(float); P = np.eye(X.shape[1]) * 4.0; P[-1, -1] = 0
        b = np.linalg.solve(X.T @ X + P, X.T @ y); sig = float(np.std(y - X @ b)) or 13.5
        for r in cur.itertuples():
            m = b[ix[r.home_team]] - b[ix[r.away_team]] + (0 if r.location == "Neutral" else b[-1])
            ph, pa = pml(r.home_moneyline), pml(r.away_moneyline)
            rows.append(dict(season=s, wk=wk, y=(1.0 if r.result > 0 else 0.0 if r.result < 0 else 0.5),
                             marge=ph + pa - 1, pm=ph / (ph + pa), pin=phi(m / sig), p135=phi(m / max(sig, 13.5)),
                             mlh=r.home_moneyline, mla=r.away_moneyline))
d = pd.DataFrame(rows)
print(f"[2-3] semaines où l'entraînement contient un match du même jour ou après : {fuite}")
print(f"[1] {len(d)} matchs ; marge moyenne {d.marge.mean()*100:.2f} % ; marges < 1 % : {(d.marge < .01).sum()} ; matchs nuls : {(d.y == .5).sum()}")
ll = lambda y, p: -(y * np.log(p) + (1 - y) * np.log(1 - p))
W = [0.0, 0.10, 0.15, 0.25]
for nom in ("pin", "p135"):
    for w in W: d[f"{nom}{int(w*100)}"] = [melanger(a, c, w) for a, c in zip(d.pm, d[nom])]
rng = np.random.default_rng(7)
def boot(val, cle, n=4000, poids=None):
    u = np.unique(cle); grp = [np.where(cle == k)[0] for k in u]
    S = np.array([val[i].sum() for i in grp]); N = np.array([len(i) if poids is None else poids[i].sum() for i in grp])
    t = []
    for _ in range(n):
        k = rng.integers(0, len(u), len(u)); t.append(S[k].sum() / N[k].sum())
    return np.percentile(t, [2.5, 97.5])
blocs = {"1 semaine": d.season.astype(str) + "-" + d.wk.astype(str),
         "4 semaines": d.season.astype(str) + "-" + (d.wk // 4).astype(str),
         "saison entière": d.season.astype(str)}
for propre, dd in (("tous les matchs", d), ("sans matchs nuls ni marge < 1 %", d[(d.y != .5) & (d.marge >= .01)])):
    base = ll(dd.y, dd.pin0.values)
    print(f"\n=== [6-7] {propre} ({len(dd)}) — 100 % marché : {base.mean():.5f} ===")
    for w in W[1:]:
        dl = (ll(dd.y, dd[f"pin{int(w*100)}"].values) - base).values
        txt = " | ".join(f"{b} [{lo:+.5f} ; {hi:+.5f}]" for b, (lo, hi) in
                         ((b, boot(dl, blocs[b].loc[dd.index].values)) for b in blocs))
        print(f"  poids {int(w*100):>2} % : Δ {dl.mean():+.5f} | {txt}")
print("\n=== [7] Par saison, Δ log loss vs 100 % marché (poids 15 % / 25 %) ===")
for s, ds in d.groupby("season"):
    b0 = ll(ds.y, ds.pin0)
    print(f"  {s} ({len(ds):>3}) : 15 % {(ll(ds.y, ds['pin15']) - b0).mean():+.5f}   25 % {(ll(ds.y, ds['pin25']) - b0).mean():+.5f}")
print("\n=== [8-9] Paris simulés, règles du bot : 3 % <= edge <= 12 % (au-delà = rejeté), cote -200 à +250 ===")
for nom, lab in (("pin", "sigma du code"), ("p135", "sigma >= 13,5 (branche)")):
    for w in W[1:]:
        g_u, mises, cle = [], [], []
        for r in d.itertuples():
            pb = d.at[r.Index, f"{nom}{int(w*100)}"]
            for p, c, gagne in ((pb, r.mlh, r.y == 1), (1 - pb, r.mla, r.y == 0)):
                if r.y == .5 or not (-200 <= c <= 250): continue
                e = p * dec(c) - 1
                if 0.03 <= e <= 0.12:
                    u = unites(p, c); mises.append(u); g_u.append(u * (dec(c) - 1) if gagne else -u)
                    cle.append(f"{r.season}-{r.wk}")
        g_u, mises, cle = np.array(g_u), np.array(mises), np.array(cle)
        flat = np.where(g_u > 0, g_u / mises, -1.0)
        lo1, hi1 = boot(flat, cle, 2000); lo2, hi2 = boot(g_u, cle, 2000, poids=mises)
        print(f"  {lab}, poids {int(w*100):>2} % : {len(g_u):>4} paris | 1 u à plat ROI {flat.mean()*100:+.1f} % [{lo1*100:+.1f} ; {hi1*100:+.1f}]"
              f" | mises Kelly du bot ROI {g_u.sum()/mises.sum()*100:+.1f} % [{lo2*100:+.1f} ; {hi2*100:+.1f}]")
