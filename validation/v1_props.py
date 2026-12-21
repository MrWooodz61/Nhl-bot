"""V1 : quelle distribution prédit le mieux « plus de X » pour chaque stat ? Validation chronologique (walk-forward).
Pour chaque match d'un joueur, on prédit avec SES matchs précédents seulement (10 derniers), à la ligne
« typique » = arrondi de sa moyenne précédente + 0.5 (comme les sites), et aussi à 0.5 pour les stats rares."""
import sys, math
import numpy as np, pandas as pd
from scipy import stats

def p_normal(v, L):            # méthode actuelle du bot (nba_props.proba_plus)
    mu = v.mean(); sd = max(v.std(ddof=1) if len(v) > 1 else 0, math.sqrt(max(mu, .5)) * 1.1)
    return 1 - stats.norm.cdf((L - mu) / sd)
def p_normal_nfl(v, L):        # nfl_props.proba_plus
    mu = v.mean(); sd = max(v.std(ddof=1) if len(v) > 1 else 0, math.sqrt(max(mu, .5)) * 1.1, .3 * mu)
    return 1 - stats.norm.cdf((L - mu) / sd)
def p_poisson(v, L):
    return 1 - stats.poisson.cdf(math.floor(L), max(v.mean(), 0.05))
def p_nb(v, L):                # binomiale négative, dispersion par moments, tirée vers Poisson (petit échantillon)
    mu = max(v.mean(), 0.05); var = v.var(ddof=1) if len(v) > 1 else mu
    var = (len(v) * var + 5 * mu) / (len(v) + 5)          # lissage vers var = mu
    if var <= mu * 1.0001:
        return p_poisson(v, L)
    r = mu * mu / (var - mu); p = r / (r + mu)
    return 1 - stats.nbinom.cdf(math.floor(L), r, p)

def ll(p, y):
    p = np.clip(p, 1e-4, 1 - 1e-4); return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))

def tester(df, joueur, ordre, col, fonctions, n=10, min_n=5, lignes="typ"):
    res = {k: [] for k in fonctions}; ys = []
    for _, g in df.sort_values(ordre).groupby(joueur):
        x = g[col].astype(float).values
        for i in range(min_n, len(x)):
            v = x[max(0, i - n):i]
            L = math.floor(v.mean()) + 0.5 if lignes == "typ" else 0.5
            ys.append(float(x[i] > L))
            for k, f in fonctions.items():
                res[k].append(f(v, L))
    ys = np.array(ys)
    return len(ys), ys.mean(), {k: (round(ll(np.array(p), ys), 4), round(float(np.mean(p)), 3)) for k, p in res.items()}

nba = pd.read_csv("/tmp/val/cache_joueurs_nba.csv")
nba = nba[nba["MIN"].astype(float) > 0]
F = {"normale (bot)": p_normal, "poisson": p_poisson, "binom. nég.": p_nb}
print("NBA (feuilles de match ESPN, ordre = id du match)")
for col, lig in [("3PT", "typ"), ("3PT", "half"), ("REB", "typ"), ("AST", "typ"), ("PTS", "typ")]:
    n, base, r = tester(nba, "joueur", "match_id", col, F, lignes=lig)
    print(f"  {col:4} ligne {'0.5' if lig=='half' else 'typique'} : n={n}, taux réel {base:.3f} ->", r)

w = pd.read_csv("/tmp/val/nfl_week.csv", low_memory=False)
w = w[w.season_type == "REG"]
w["TD"] = w["rushing_tds"].fillna(0) + w["receiving_tds"].fillna(0)
F2 = {"normale (bot)": p_normal_nfl, "poisson": p_poisson, "binom. nég.": p_nb}
print("NFL (nflverse 2026, ordre = semaine)")
for col, lig, filtre in [("receptions", "typ", "targets"), ("receptions", "half", "targets"),
                         ("receiving_yards", "typ", "targets"), ("rushing_yards", "typ", "carries"), ("TD", "half", "targets")]:
    d = w[w[filtre].fillna(0) > 0]
    fs = F2 if col in ("receptions", "TD") else {"normale (bot)": p_normal_nfl}
    n, base, r = tester(d, "player_id", "week", col, fs, n=8, min_n=4, lignes=lig)
    print(f"  {col:15} ligne {'0.5' if lig=='half' else 'typique'} : n={n}, taux réel {base:.3f} ->", r)
