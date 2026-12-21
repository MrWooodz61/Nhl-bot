import sys, numpy as np, pandas as pd
from scipy import stats
sys.path.insert(0, '.'); from boot import bootstrap, fmt
g = pd.read_csv("/home/claude/nflverse/nfldata/data/games.csv")
g = g[g.result.notna() & g.spread_line.notna() & (g.game_type == "REG")]
SIG = 13.5; K = np.arange(-70, 71)
def pmf_norm(mu):
    p = stats.norm.cdf(K + .5, mu, SIG) - stats.norm.cdf(K - .5, mu, SIG); return p / p.sum()
def multiplicateurs(tr):
    obs = np.zeros(141); att = np.zeros(141)
    for mu, r in zip(tr.spread_line, tr.result):
        att += pmf_norm(mu); obs[int(r) + 70] += 1
    m = (obs + 1) / (att + 1)
    sym = np.array([(m[70 + a] + m[70 - a]) / 2 if a else m[70] for a in range(71)])
    return np.array([sym[abs(k)] for k in K])
def resid_emp(tr):      # alternative : distribution historique des erreurs (résultat - ligne du marché), lissée
    e = (tr.result - tr.spread_line).values
    return e
tr = g[(g.season >= 2010) & (g.season <= 2019)]; te = g[g.season >= 2020]
M = multiplicateurs(tr); E = resid_emp(tr)
def p_cover(pmf, L):      # P(résultat > L | pas d'égalité)
    w = pmf[K > L].sum(); l = pmf[K < L].sum(); return w / (w + l)
rows = []
for gid, se, mu, r in zip(te.game_id, te.season, te.spread_line, te.result):
    pn = pmf_norm(mu); pk = pn * M; pk /= pk.sum()
    # empirique : P(résultat = k) = fréquence de (k - mu) parmi les erreurs passées, arrondie (lissée +0,5)
    pe = np.array([np.mean(np.abs(E - (k - mu)) < 0.5) for k in K]) + 1e-4; pe /= pe.sum()
    for L in np.arange(np.floor(mu) - 3, np.floor(mu) + 3.5, 0.5):
        if r == L: continue
        rows.append((gid, se, mu, L, float(r > L), p_cover(pn, L), p_cover(pk, L), p_cover(pe, L)))
d = pd.DataFrame(rows, columns=["g", "saison", "mu", "L", "y", "norm", "cle", "emp"])
print("TOTAL nombres clés vs normale :", fmt(bootstrap(d.norm.values, d.cle.values, d.y.values, d.g.values)))
print("TOTAL empirique vs normale    :", fmt(bootstrap(d.norm.values, d.emp.values, d.y.values, d.g.values)))
print("TOTAL nombres clés vs empirique:", fmt(bootstrap(d.emp.values, d.cle.values, d.y.values, d.g.values)))
for se, x in d.groupby("saison"):
    print(f"  saison {se}:", fmt(bootstrap(x.norm.values, x.cle.values, x.y.values, x.g.values, B=1500)))
d["fav"] = np.where(d.mu.abs() < 0.5, "pick'em", np.where(d.mu.abs() <= 6.5, "petit écart (≤6,5)", "gros écart (>6,5)"))
for k, x in d.groupby("fav"):
    print(f"  {k}:", fmt(bootstrap(x.norm.values, x.cle.values, x.y.values, x.g.values, B=1500)))
x = d[d.L.abs().isin([2.5, 3, 3.5, 6.5, 7, 7.5])]
print("  lignes autour de 3 et 7:", fmt(bootstrap(x.norm.values, x.cle.values, x.y.values, x.g.values, B=1500)))
# normalisation et fréquences
pk = pmf_norm(3) * M; print("somme pmf corrigée (avant normalisation):", round(pk.sum(), 3))
fr = pd.Series(tr.result.abs().astype(int)).value_counts(normalize=True)
print("fréquence réelle |écart| 3 :", round(fr.get(3, 0), 3), " 7 :", round(fr.get(7, 0), 3), " >14 :", round(fr[fr.index > 14].sum(), 3))
