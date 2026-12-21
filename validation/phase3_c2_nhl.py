import sys, numpy as np, pandas as pd
from math import erf, sqrt
sys.path.insert(0, '.'); from boot import bootstrap, fmt, calib
exec(open('v2_gardien.py').read().split('dates = sorted')[0])
dates = sorted(s.date.unique()); P = {}; Y = []; G = []
for K in (0, 1, 3):
    ps = []; ys = []; gs = []
    for j, d in enumerate(dates):
        if j < 20: continue
        tr, te = s[s.date < d], s[s.date == d]
        b, sig = fit(tr, K)
        for _, r in te.iterrows():
            m = b[ix[r.dom]] - b[ix[r.vis]] + b[-1] + K * (r.g_d - r.g_v)
            ps.append(0.5 * (1 + erf(m / (sig * sqrt(2))))); ys.append(float(r.marge > 0)); gs.append(r.id)
    P[K] = np.array(ps); Y = np.array(ys); G = np.array(gs)
print("K=1 vs K=0 :", fmt(bootstrap(P[0], P[1], Y, G)))
print("K=1 vs K=3 :", fmt(bootstrap(P[3], P[1], Y, G)))
print("K=0 vs K=3 :", fmt(bootstrap(P[3], P[0], Y, G)))
print("calibration K=1 :"); [print("  ", c) for c in calib(P[1], Y)]
