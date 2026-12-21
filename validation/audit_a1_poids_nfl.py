"""Audit final : poids marché/modèle NFL (vainqueur), hors échantillon, chronologique.
Modèle = réplique de equipes.construire_modele (ridge lam=4 sur l'écart, saison en cours seulement,
avant le match). Pas d'EPA ni de QB (non disponibles historiquement ici) -> proxy du vrai modèle.
Marché = moneylines nfldata sans marge. Bootstrap par SEMAINE (blocs temporels), 4000 tirages."""
import numpy as np, pandas as pd, sys
from math import erf, sqrt, log, exp
g = pd.read_csv(sys.argv[1])
g = g[(g.game_type == "REG") & g.home_moneyline.notna() & g.result.notna() & (g.season >= 2012)].copy()
g["gameday"] = pd.to_datetime(g.gameday)
phi = lambda z: 0.5 * (1 + erf(z / sqrt(2)))
def p_ml(c): return -c / (-c + 100) if c < 0 else 100 / (c + 100)
def melanger(pm, pmod, w):
    pm = min(.98, max(.02, pm)); pmod = min(pm + .2, .98, max(pm - .2, .02, pmod))
    lg = lambda p: log(p / (1 - p))
    return 1 / (1 + exp(-((1 - w) * lg(pm) + w * lg(pmod))))
rows = []
for s, gs in g.groupby("season"):
    gs = gs.sort_values("gameday")
    for wk in sorted(gs.week.unique()):
        av, cur = gs[gs.week < wk], gs[gs.week == wk]
        if len(av) < 16: continue
        eq = sorted(set(gs.home_team) | set(gs.away_team)); ix = {e: i for i, e in enumerate(eq)}
        X = np.zeros((len(av), len(eq) + 1))
        for k, (h, a, loc) in enumerate(zip(av.home_team, av.away_team, av.location)):
            X[k, ix[h]], X[k, ix[a]], X[k, -1] = 1, -1, 0 if loc == "Neutral" else 1
        y = av.result.values.astype(float)
        P = np.eye(X.shape[1]) * 4.0; P[-1, -1] = 0
        b = np.linalg.solve(X.T @ X + P, X.T @ y)
        sig_in = float(np.std(y - X @ b)) or 13.5
        for r in cur.itertuples():
            if r.result == 0: continue
            m = b[ix[r.home_team]] - b[ix[r.away_team]] + (0 if r.location == "Neutral" else b[-1])
            ph, pa = p_ml(r.home_moneyline), p_ml(r.away_moneyline)
            rows.append(dict(season=s, bloc=f"{s}-{wk}", y=int(r.result > 0), pm=ph / (ph + pa), mlh=r.home_moneyline, mla=r.away_moneyline,
                             pin=phi(m / sig_in), p135=phi(m / 13.5), sig_in=sig_in, wk=wk))
d = pd.DataFrame(rows)
ll = lambda y, p: -(y * np.log(p) + (1 - y) * np.log(1 - p))
W = [0, .10, .15, .25, .30, .50]
for nom in ("pin", "p135"):
    for w in W:
        d[f"{nom}_{w}"] = [melanger(a, c, w) for a, c in zip(d.pm, d[nom])]
blocs = d.bloc.values; ub = np.unique(blocs); rng = np.random.default_rng(1)
idx = {b: np.where(blocs == b)[0] for b in ub}
def boot(delta):
    sums = np.array([delta[idx[b]].sum() for b in ub]); ns = np.array([len(idx[b]) for b in ub])
    t = [sums[k].sum() / ns[k].sum() for k in (rng.integers(0, len(ub), len(ub)) for _ in range(4000))]
    return np.percentile(t, [2.5, 97.5])
print(f"{len(d)} matchs, {len(ub)} semaines, saisons {d.season.min()}-{d.season.max()}")
print(f"sigma intra-échantillon : médiane {d.sig_in.median():.1f}, semaines 2-4 : {d[d.wk<=4].sig_in.median():.1f}")
base = ll(d.y, d.pin_0)
print(f"100 % marché : log loss {base.mean():.5f}  Brier {((d.y-d.pin_0)**2).mean():.5f}")
for nom, lab in (("pin", "sigma intra (code actuel)"), ("p135", "sigma fixe 13,5")):
    print(f"-- modèle avec {lab} ; modèle seul : {ll(d.y, d[nom].clip(.01,.99)).mean():.5f}")
    for w in W[1:]:
        l = ll(d.y, d[f"{nom}_{w}"]); lo, hi = boot((l - base).values)
        print(f"   {int(100-100*w)}/{int(100*w)} : {l.mean():.5f}  Δ vs marché {l.mean()-base.mean():+.5f} [{lo:+.5f} ; {hi:+.5f}]")
# calibration du modèle seul et du marché
for nom in ("pm", "pin"):
    p = d[nom] if nom == "pm" else d.pin
    c = pd.cut(p, [0, .3, .4, .5, .6, .7, 1]); t = d.groupby(c, observed=True).agg(n=("y", "size"), pred=(nom, "mean"), reel=("y", "mean"))
    print(nom, t.round(3).to_string())

def dec(c): return 1 + 100 / -c if c < 0 else 1 + c / 100
print("-- Simulation : pari si 3 % <= edge <= 12 %, cote entre -200 et +250, 1 u à plat --")
for nom in ("pin",):
    for w in (.10, .15, .25, .35):
        if f"{nom}_{w}" not in d: d[f"{nom}_{w}"] = [melanger(a, c, w) for a, c in zip(d.pm, d[nom])]
        gains, blocs_p = [], []
        for r in d.itertuples():
            pb = getattr(r, f"{nom}_{w}".replace(".", "_")) if False else d.at[r.Index, f"{nom}_{w}"]
            for p, c, gagne in ((pb, r.mlh, r.y == 1), (1 - pb, r.mla, r.y == 0)):
                if not (-200 <= c <= 250): continue
                e = p * dec(c) - 1
                if .03 <= e <= .12:
                    gains.append(dec(c) - 1 if gagne else -1.0); blocs_p.append(r.bloc)
        gains = np.array(gains); bp = np.array(blocs_p); ub2 = np.unique(bp)
        ix2 = {b: np.where(bp == b)[0] for b in ub2}
        t = []
        for _ in range(2000):
            k = rng.integers(0, len(ub2), len(ub2)); sel = np.concatenate([ix2[ub2[j]] for j in k]); t.append(gains[sel].mean())
        lo, hi = np.percentile(t, [2.5, 97.5])
        print(f"   poids modèle {int(w*100)} % : {len(gains)} paris, ROI {gains.mean()*100:+.1f} % [IC95 {lo*100:+.1f} ; {hi*100:+.1f}]")
