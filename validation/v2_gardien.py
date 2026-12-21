"""V2 : poids du gardien (K) dans le gagnant LNH — validation chronologique sur la saison 2026-27."""
import numpy as np, pandas as pd
from math import erf, sqrt
s = pd.read_csv("/tmp/val/cache_saison_lnh.csv").sort_values(["date", "id"]).reset_index(drop=True)
dep = pd.read_csv("/tmp/val/cache_departs_lnh.csv").sort_values(["date", "id"])
PRIOR_TIRS, TIRS, LAM = 1000, 28, 30
# effet du gardien AVANT chaque match (seulement ses matchs précédents)
dep["tirs_av"] = dep.groupby("gardien")["tirs"].cumsum() - dep["tirs"]
dep["buts_av"] = dep.groupby("gardien")["buts"].cumsum() - dep["buts"]
cum = dep.groupby("date")[["tirs", "buts"]].sum().cumsum().shift(1)
moy = (1 - cum["buts"] / cum["tirs"]).fillna(.9)
dep["effet"] = [((t - b + PRIOR_TIRS * moy[d]) / (t + PRIOR_TIRS) - moy[d]) * TIRS for t, b, d in zip(dep.tirs_av, dep.buts_av, dep.date)]
eff = dep.set_index(["id", "equipe"])["effet"]
s["g_d"] = [eff.get((i, e), 0.0) for i, e in zip(s.id, s.dom)]
s["g_v"] = [eff.get((i, e), 0.0) for i, e in zip(s.id, s.vis)]
eq = sorted(set(s.dom) | set(s.vis)); ix = {e: i for i, e in enumerate(eq)}
def fit(sub, K):
    X = np.zeros((len(sub), len(eq) + 1))
    for k, (d, v) in enumerate(zip(sub.dom, sub.vis)): X[k, ix[d]], X[k, ix[v]], X[k, -1] = 1, -1, 1
    y = sub.marge.values - K * (sub.g_d.values - sub.g_v.values)
    P = np.eye(X.shape[1]) * LAM; P[-1, -1] = 0
    b = np.linalg.solve(X.T @ X + P, X.T @ y); return b, float(np.std(y - X @ b)) or 2.3
dates = sorted(s.date.unique()); res = {}
for K in (0, 0.5, 1, 1.5, 2, 3):
    ps, ys = [], []
    for j, d in enumerate(dates):
        if j < 20: continue                      # 20 premiers jours : pas assez de matchs
        tr, te = s[s.date < d], s[s.date == d]
        b, sig = fit(tr, K)
        for _, r in te.iterrows():
            m = b[ix[r.dom]] - b[ix[r.vis]] + b[-1] + K * (r.g_d - r.g_v)
            ps.append(0.5 * (1 + erf(m / (sig * sqrt(2))))); ys.append(float(r.marge > 0))
    p, y = np.clip(np.array(ps), 1e-4, 1 - 1e-4), np.array(ys)
    res[K] = (len(y), round(-np.mean(y*np.log(p)+(1-y)*np.log(1-p)), 4), round(np.mean((p-y)**2), 4))
base = s[s.date >= dates[20]]; pr = (s[s.date < dates[20]].marge > 0).mean()
print("référence (taux domicile fixe):", round(-np.mean(np.where(base.marge>0, np.log(.54), np.log(.46))),4))
for K, v in res.items(): print(f"K={K}: n={v[0]} log loss={v[1]} Brier={v[2]}")
