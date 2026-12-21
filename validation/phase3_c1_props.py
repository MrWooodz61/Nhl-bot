import sys, math, numpy as np, pandas as pd
sys.path.insert(0, '..'); sys.path.insert(0, '.')
import distributions as D
from boot import bootstrap, fmt, calib
def collecte(df, joueur, ordre, col, n, min_n, lignes, partie):
    rows = []
    for _, g in df.sort_values(ordre).groupby(joueur):
        x = g[col].astype(float).values; mid = g[partie].values
        for i in range(min_n, len(x)):
            v = x[max(0, i - n):i]
            L = math.floor(v.mean()) + 0.5 if lignes == "typ" else 0.5
            rows.append((v, L, float(x[i] > L), mid[i]))
    return rows
def evalue(rows, stat, plancher, nom):
    old = np.array([D.normale_plus(v, L, plancher) for v, L, _, _ in rows])
    new = np.array([D.proba_plus(v, L, stat, plancher) for v, L, _, _ in rows])
    y = np.array([r[2] for r in rows]); grp = np.array([r[3] for r in rows])
    print(f"{nom:32}", fmt(bootstrap(old, new, y, grp)))
    return new, y
nba = pd.read_csv("/tmp/val/cache_joueurs_nba.csv"); nba = nba[nba.MIN.astype(float) > 0]
cal = {}
for col, lig in [("3PT", "typ"), ("3PT", "half"), ("REB", "typ"), ("AST", "typ"), ("PTS", "typ")]:
    rows = collecte(nba, "joueur", "match_id", col, 10, 5, lig, "match_id")
    p, y = evalue(rows, col, 0.0, f"NBA {col} ligne {'0,5' if lig=='half' else 'typique'}")
    cal[f"NBA {col} {lig}"] = (p, y)
w = pd.read_csv("/tmp/val/nfl_week.csv", low_memory=False); w = w[w.season_type == "REG"]
for col, stat, lig, f in [("receptions", "REC", "typ", "targets"), ("receptions", "REC", "half", "targets"),
                           ("receiving_yards", "REC_YDS", "typ", "targets")]:
    d = w[w[f].fillna(0) > 0]
    rows = collecte(d, "player_id", "week", col, 8, 4, lig, "game_id")
    p, y = evalue(rows, stat, 0.3, f"NFL {col} ligne {'0,5' if lig=='half' else 'typique'}")
    cal[f"NFL {col} {lig}"] = (p, y)
print("\nCALIBRATION (nouvelle loi)")
for k, (p, y) in cal.items():
    print(k); [print("   ", c) for c in calib(p, y)]
