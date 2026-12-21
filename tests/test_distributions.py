"""Tests 3.1 : lois de probabilité des props (vérifiées contre scipy)."""
import math, os, sys
import numpy as np
from scipy import stats
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import distributions as D


def test_poisson_contre_scipy():
    for mu in (0.3, 0.6, 1.2, 4.7):
        for L in (0.5, 1.5, 3.5):
            assert abs(D.poisson_plus(mu, L) - (1 - stats.poisson.cdf(math.floor(L), mu))) < 1e-9


def test_binom_neg_contre_scipy():
    v = [0, 3, 1, 0, 5, 2, 0, 4, 1, 6]
    n = len(v); mu = np.mean(v); var = np.var(v, ddof=1)
    var = (n * var + 5 * mu) / (n + 5)
    r = mu * mu / (var - mu); p = r / (r + mu)
    for L in (0.5, 1.5, 2.5, 4.5):
        assert abs(D.binom_neg_plus(v, L) - (1 - stats.nbinom.cdf(math.floor(L), r, p))) < 1e-9


def test_binom_neg_revient_a_poisson_si_pas_dispersee():
    v = [1, 1, 1, 1, 1, 1]
    assert abs(D.binom_neg_plus(v, 0.5) - D.poisson_plus(1.0, 0.5)) < 1e-12


def test_gamma_contre_scipy():
    v = [45, 12, 80, 33, 61, 9, 55, 70]
    n = len(v); mu = np.mean(v); var = max(np.var(v, ddof=1), mu)
    var = (n * var + 5 * max(var, mu * mu * 0.35)) / (n + 5)
    k, th = mu * mu / var, var / mu
    for L in (20.5, 45.5, 70.5):
        assert abs(D.gamma_plus(v, L) - (1 - stats.gamma.cdf(L, k, scale=th))) < 1e-7


def test_normale_identique_a_avant():
    # même calcul que l'ancien nba_props.proba_plus
    v = np.array([22, 31, 18, 27, 25, 30, 19, 24, 28, 21], dtype=float)
    mu = v.mean(); sd = max(v.std(ddof=1), math.sqrt(mu) * 1.1)
    ancien = 1 - stats.norm.cdf((24.5 - mu) / sd)
    assert abs(D.normale_plus(v, 24.5) - ancien) < 1e-9


def test_petite_ligne_moins_optimiste_que_la_normale():
    v = [0, 1, 0, 2, 0, 1, 0, 0, 1, 1]       # 0,6 tir de 3 par match
    assert D.proba_plus(v, 0.5, "3PT") < D.normale_plus(v, 0.5) - 0.05


def test_lois_retenues():
    # phase 3 : seulement là où le gain est significatif (bootstrap apparié par match)
    assert D.LOI["3PT"] == "binom_neg" and D.LOI["REB"] == "binom_neg"
    assert all(D.LOI[k] == "normale" for k in ("AST", "PTS", "REC", "REC_YDS", "RUSH_YDS", "PASS_YDS"))
