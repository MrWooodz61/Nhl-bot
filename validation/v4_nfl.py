"""V4 : écart NFL — loi normale vs loi discrète ajustée aux nombres clés (3, 7...). Train 2010-2019, test 2020-2025."""
import numpy as np, pandas as pd
from scipy import stats
g = pd.read_csv("/home/claude/nflverse/nfldata/data/games.csv")
g = g[g.result.notna() & g.spread_line.notna() & (g.game_type == "REG")]
SIG = 13.5
def pmf_normal(mu):
    k = np.arange(-60, 61); p = stats.norm.cdf(k + .5, mu, SIG) - stats.norm.cdf(k - .5, mu, SIG); return k, p / p.sum()
tr = g[(g.season >= 2010) & (g.season <= 2019)]
# multiplicateur de fréquence de chaque écart final (|k|), estimé sur l'entraînement
obs = np.zeros(121); att = np.zeros(121)
for mu, r in zip(tr.spread_line, tr.result):
    k, p = pmf_normal(mu); att += p; obs[int(r) + 60] += 1
mult = (obs + 1) / (att + 1)
sym = {}
for a in range(0, 61): sym[a] = (mult[60 + a] + mult[60 - a]) / 2 if a else mult[60]
M = np.array([sym[abs(x)] for x in range(-60, 61)])
def pmf_cle(mu):
    k, p = pmf_normal(mu); p = p * M; return k, p / p.sum()
te = g[g.season >= 2020]
res = {"normale": [], "nombres clés": []}; ys = []
for mu, r in zip(te.spread_line, te.result):
    for L in np.arange(np.floor(mu) - 3, np.floor(mu) + 3.5, 0.5):   # lignes autour du marché
        if r == L: continue                                          # push : remboursé
        ys.append(float(r > L))
        for nom, f in (("normale", pmf_normal), ("nombres clés", pmf_cle)):
            k, p = f(mu); pc = p[k > L].sum(); pp = p[k == L].sum()
            res[nom].append(pc / (1 - pp))                           # proba de gagner sachant pas de push
y = np.array(ys)
for nom, p in res.items():
    p = np.clip(np.array(p), 1e-4, 1 - 1e-4)
    print(nom, "n=", len(y), "log loss", round(-np.mean(y*np.log(p)+(1-y)*np.log(1-p)), 5), "Brier", round(np.mean((p-y)**2), 5))
print("multiplicateurs : 3 ->", round(sym[3], 2), " 7 ->", round(sym[7], 2), " 10 ->", round(sym[10], 2), " 1 ->", round(sym[1], 2), " 0 ->", round(sym[0], 2))
