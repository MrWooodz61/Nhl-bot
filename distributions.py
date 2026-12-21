"""3.1 (20 déc. 2026) : la bonne loi de probabilité pour chaque statistique de joueur.

Validation chronologique (chaque match prédit avec les matchs PRÉCÉDENTS seulement) sur les feuilles
de match NBA de la saison (1591 prédictions) et nflverse 2026 (1741 prédictions) — script valid/v1_props.py :

  stat                     loi normale (avant)   meilleure loi          log loss (plus bas = mieux)
  NBA tirs de 3 (ligne typ.)     0,6365          Poisson / bin. nég.    0,6131 / 0,6147
  NBA tirs de 3 (ligne 0,5)      0,5267          binomiale négative     0,5122
  NBA rebonds                    0,6865          binomiale négative     0,6806
  NBA passes                     0,6773          (égalité)              0,6761 Poisson / 0,6776 bin. nég.
  NBA points                     0,6913          normale (égalité)      0,6913
  NFL attrapés                   0,6759          binomiale négative     0,6740
  NFL verges sur réception       0,6924          gamma                  0,6905
  NFL verges au sol / passe      0,6936 / 0,6929 normale (gamma pire)   —

La loi normale surestimait systématiquement le « plus » (ex. tirs de 3 : 45,6 % prédit en moyenne contre
37,0 % observé). On garde la normale seulement là où elle n'est pas battue (points, verges au sol et à la passe).
Pur Python (pas de scipy sur Streamlit Cloud) ; vérifié contre scipy dans tests/test_distributions.py.
"""
from math import erf, exp, floor, lgamma, log, sqrt

LISSAGE_VAR = 5.0     # la variance observée est tirée vers celle de Poisson comme si on avait 5 matchs de plus


def _moy_var(valeurs):
    v = [float(x) for x in valeurs]
    n = len(v)
    mu = sum(v) / n if n else 0.0
    var = sum((x - mu) ** 2 for x in v) / (n - 1) if n > 1 else mu
    return n, mu, var


def phi(x: float) -> float:
    return 0.5 * (1 + erf(x / sqrt(2)))


def poisson_plus(mu: float, ligne: float) -> float:
    """P(X > ligne), X ~ Poisson(mu)."""
    mu = max(mu, 0.05)
    k_max = int(floor(ligne))
    if k_max < 0:
        return 1.0
    terme, cdf = exp(-mu), 0.0
    for k in range(k_max + 1):
        if k > 0:
            terme *= mu / k
        cdf += terme
    return max(0.0, min(1.0, 1 - cdf))


def binom_neg_plus(valeurs, ligne: float) -> float:
    """P(X > ligne) avec une binomiale négative (comptes plus dispersés que Poisson). Dispersion par la
    méthode des moments, variance lissée vers Poisson pour les petits échantillons."""
    n, mu, var = _moy_var(valeurs)
    mu = max(mu, 0.05)
    var = (n * var + LISSAGE_VAR * mu) / (n + LISSAGE_VAR)
    if var <= mu * 1.0001:
        return poisson_plus(mu, ligne)
    r = mu * mu / (var - mu)
    p = r / (r + mu)
    k_max = int(floor(ligne))
    if k_max < 0:
        return 1.0
    log_t = r * log(p)            # P(X = 0)
    cdf = exp(log_t)
    for k in range(1, k_max + 1):
        log_t += log((k - 1 + r) / k) + log(1 - p)
        cdf += exp(log_t)
    return max(0.0, min(1.0, 1 - cdf))


def _gamma_inc_reg(a: float, x: float) -> float:
    """P(a, x) : gamma incomplète régularisée (Numerical Recipes : série puis fraction continue)."""
    if x <= 0:
        return 0.0
    if x < a + 1:
        s, t, ap = 1.0 / a, 1.0 / a, a
        for _ in range(500):
            ap += 1
            t *= x / ap
            s += t
            if abs(t) < abs(s) * 1e-12:
                break
        return s * exp(-x + a * log(x) - lgamma(a))
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-12:
            break
    return 1 - exp(-x + a * log(x) - lgamma(a)) * h


def gamma_plus(valeurs, ligne: float) -> float:
    """P(X > ligne) avec une loi gamma (stats positives et asymétriques : verges sur réception)."""
    n, mu, var = _moy_var(valeurs)
    mu = max(mu, 0.5)
    var = max(var, mu)
    var = (n * var + LISSAGE_VAR * max(var, mu * mu * 0.35)) / (n + LISSAGE_VAR)
    k, theta = mu * mu / var, var / mu
    return max(0.0, min(1.0, 1 - _gamma_inc_reg(k, max(ligne, 0.0) / theta)))


def normale_plus(valeurs, ligne: float, plancher_rel: float = 0.0) -> float:
    """La méthode d'avant (gardée là où elle n'est pas battue)."""
    n, mu, var = _moy_var(valeurs)
    sd = max(sqrt(var) if n > 1 else 0.0, sqrt(max(mu, 0.5)) * 1.1, plancher_rel * mu)
    return max(0.0, min(1.0, 1 - phi((ligne - mu) / sd)))


# statistique du bot -> loi retenue par la validation
# Contre-audit (phase 3, bootstrap apparié par match, IC 95 %, valid3/c1_props.py) : on ne change que là où le gain
# est robuste. Tirs de 3 : Δlog loss −0,0218 [−0,0335 ; −0,0098] ; ligne 0,5 : −0,0144 [−0,0259 ; −0,0022] ;
# rebonds : −0,0058 [−0,0107 ; −0,0007]. Passes, points, attrapés et verges NFL : gain NON significatif -> on garde
# la loi normale d'avant (les fonctions binom_neg_plus / gamma_plus restent disponibles pour de futurs tests).
LOI = {"3PT": "binom_neg", "REB": "binom_neg", "AST": "normale", "PTS": "normale",
       "REC": "normale", "REC_YDS": "normale", "RUSH_YDS": "normale", "PASS_YDS": "normale"}


def proba_plus(valeurs, ligne: float, stat: str, plancher_rel: float = 0.0) -> float:
    loi = LOI.get(stat, "normale")
    if loi == "binom_neg":
        return binom_neg_plus(valeurs, ligne)
    if loi == "gamma":
        return gamma_plus(valeurs, ligne)
    return normale_plus(valeurs, ligne, plancher_rel)
