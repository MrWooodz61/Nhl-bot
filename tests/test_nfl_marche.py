"""NFL paris de match à 100 % marché ; props NFL et autres sports inchangés."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui, equipes


def test_nfl_match_100_pourcent_marche():
    assert equipes.poids_match("NFL", 0.15) == 0.0
    p = equipes.melanger(0.55, 0.80, equipes.poids_match("NFL", 0.15))
    assert abs(p - 0.55) < 1e-9


def test_autres_sports_inchanges():
    assert equipes.poids_match("NBA", 0.15) == min(1.0, 0.15 + ui.BONUS_POIDS_EQUIPE)
    assert set(equipes.POIDS_MODELE_MATCH) == {"NFL"}


def test_props_nfl_inchanges():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "equipes.py")).read()
    assert src.count("poids_match(sp, poids)") == 1          # une seule ligne : les paris de match
    assert "max(p_m - 0.2, 0.05, p_mod)), poids)" in src       # props : toujours le curseur


def test_mode_strict_par_defaut(monkeypatch):
    import pandas as pd
    cand = pd.DataFrame({"Book": ["bet365", "bet365 (cote typique)"], "type": ["équipe", "équipe"]})
    monkeypatch.setattr(ui, "mode_cotes", lambda: "A")
    s = ui.seuils_edge(cand, 0.03)
    assert abs(s.iloc[0] - 0.03) < 1e-12 and s.iloc[1] > 1.0      # vraie cote : 3 % ; estimée : jamais
    monkeypatch.setattr(ui, "mode_cotes", lambda: "B")
    assert abs(ui.seuils_edge(cand, 0.03).iloc[1] - 0.03) < 1e-12  # mode B : comportement d'avant
    assert ui.MODE_COTES == "A"


def test_mode_par_defaut_sans_secret():
    assert ui.mode_cotes() == "A"


def test_props_nba_lois():
    import distributions as dist
    assert dist.LOI["3PT"] == "binom_neg" and dist.LOI["REB"] == "binom_neg"
    assert dist.LOI.get("AST", "normale") == "normale" and dist.LOI.get("PTS", "normale") == "normale"
    v = [2, 3, 1, 4, 2, 3, 2, 5, 1, 3]
    p = dist.proba_plus(v, 2.5, "3PT")
    assert 0 < p < 1


def test_props_points_identiques_a_avant():
    # normale : même formule que l'ancien nba_props (écart-type au moins 1,1 × √moyenne)
    import distributions as dist
    from math import erf, sqrt
    import numpy as np
    v = np.array([20, 25, 18, 30, 22, 27, 19, 24.0])
    mu, sd = v.mean(), max(v.std(ddof=1), sqrt(max(v.mean(), .5)) * 1.1)
    ancien = 1 - 0.5 * (1 + erf((22.5 - mu) / sd / sqrt(2)))
    assert abs(dist.proba_plus(v, 22.5, "PTS") - ancien) < 1e-9
