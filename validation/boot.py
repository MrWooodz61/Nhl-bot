import numpy as np
def ll(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6); return -(y * np.log(p) + (1 - y) * np.log(1 - p))
def bootstrap(pa, pb, y, grp, B=4000, seed=0):
    """Différence moyenne (b - a) de log loss et Brier, bootstrap apparié par groupe (match). Négatif = b meilleur."""
    rng = np.random.default_rng(seed)
    dl = ll(pb, y) - ll(pa, y); db = (pb - y) ** 2 - (pa - y) ** 2
    u, inv = np.unique(grp, return_inverse=True)
    sl = np.bincount(inv, dl); sb = np.bincount(inv, db); n = np.bincount(inv)
    G = len(u); res_l, res_b = [], []
    for _ in range(B):
        k = rng.integers(0, G, G)
        res_l.append(sl[k].sum() / n[k].sum()); res_b.append(sb[k].sum() / n[k].sum())
    return (dl.mean(), np.percentile(res_l, 2.5), np.percentile(res_l, 97.5),
            db.mean(), np.percentile(res_b, 2.5), np.percentile(res_b, 97.5), G, len(y))
def fmt(r):
    return (f"Δlog loss {r[0]:+.4f} [IC95 {r[1]:+.4f} ; {r[2]:+.4f}] · ΔBrier {r[3]:+.5f} [{r[4]:+.5f} ; {r[5]:+.5f}]"
            f" · {r[6]} groupes, {r[7]} obs" + ("  ✅ robuste" if r[2] < 0 else ("  ❌ pire" if r[1] > 0 else "  ⚠️ non significatif")))
def calib(p, y, bins=(0, .2, .3, .4, .5, .6, .7, .8, 1)):
    out = []
    for a, b in zip(bins[:-1], bins[1:]):
        m = (p >= a) & (p < b)
        if m.sum() >= 30: out.append(f"{a:.1f}-{b:.1f}: prédit {p[m].mean():.3f} / réel {y[m].mean():.3f} (n={m.sum()})")
    return out
