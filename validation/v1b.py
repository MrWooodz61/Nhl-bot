import math, numpy as np, pandas as pd
from scipy import stats
exec(open('v1_props.py').read().split('nba = pd.read_csv')[0])
def p_gamma(v, L):   # gamma par moments (stats positives et asymétriques : verges, points)
    mu = max(v.mean(), .5); var = max(v.var(ddof=1) if len(v) > 1 else mu, mu)
    var = (len(v) * var + 5 * max(var, mu * mu * 0.35)) / (len(v) + 5)
    k = mu * mu / var; th = var / mu
    return 1 - stats.gamma.cdf(L, k, scale=th)
def p_emp(v, L):     # empirique lissé : part des matchs au-dessus, tirée vers 0.5
    return (np.sum(v > L) + 2 * 0.45) / (len(v) + 2)
nba = pd.read_csv("/tmp/val/cache_joueurs_nba.csv"); nba = nba[nba["MIN"].astype(float) > 0]
F = {"normale (bot)": p_normal, "gamma": p_gamma, "binom. nég.": p_nb, "empirique": p_emp}
for col in ["PTS", "REB", "AST"]:
    print("NBA", col, tester(nba, "joueur", "match_id", col, F))
w = pd.read_csv("/tmp/val/nfl_week.csv", low_memory=False); w = w[w.season_type == "REG"]
F2 = {"normale (bot)": p_normal_nfl, "gamma": p_gamma, "empirique": p_emp}
for col, filt in [("receiving_yards", "targets"), ("rushing_yards", "carries"), ("passing_yards", "attempts")]:
    d = w[w[filt].fillna(0) > 0]
    print("NFL", col, tester(d, "player_id", "week", col, F2, n=8, min_n=4))
