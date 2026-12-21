"""Écarts bet365 (désactivés tant que non vérifiés) et buts prévus LNH."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import oddspapi


def _lst(h_dom=-1.5):
    l = [dict(type="spreads", periode="result", ligne=h_dom, prop=False, issue="1", joueur=None, prix=2.40, principale=True),
         dict(type="spreads", periode="result", ligne=-h_dom, prop=False, issue="2", joueur=None, prix=1.60, principale=True),
         dict(type="totals", periode="result", ligne=6.5, prop=False, issue="Over", joueur=None, prix=1.90, principale=True)]
    return [{"noms": ("Florida Panthers", "St. Louis Blues"), "prix": {}, "lignes": l, "jour": ""}]


def test_ecart_desactive_par_defaut():
    assert oddspapi.ECARTS_BET365 is False
    assert oddspapi.cote_ecart(_lst(), "Florida Panthers", "St. Louis Blues", True, -1.5) is None


def test_ecart_lu_quand_active(monkeypatch):
    monkeypatch.setattr(oddspapi, "ECARTS_BET365", True)
    assert oddspapi.cote_ecart(_lst(), "Florida Panthers", "St. Louis Blues", True, -1.5) == 140    # 2,40
    assert oddspapi.cote_ecart(_lst(), "Florida Panthers", "St. Louis Blues", False, 1.5) == -167   # 1,60
    # mauvais côté ou ligne absente : pas de cote (estimée)
    assert oddspapi.cote_ecart(_lst(), "Florida Panthers", "St. Louis Blues", True, 1.5) is None
    assert oddspapi.cote_ecart(_lst(), "Florida Panthers", "St. Louis Blues", True, -2.5) is None


def test_total_inchange():
    assert oddspapi.cote_total(_lst(), "Florida Panthers", "St. Louis Blues", True, 6.5) == -111


def test_buts_prevus_coherents():
    import ast, math
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()
    fn = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "distribution"][0]
    ns = {"PRIOR_MATCHS": 10}
    exec(compile(ast.Module([fn], []), "app.py", "exec"), ns)
    import pandas as pd
    s = pd.DataFrame({"dom": ["A", "B"] * 20, "vis": ["B", "A"] * 20, "bd": [3, 3] * 20, "bv": [3, 3] * 20})
    dist = ns["distribution"](s, "A", "B", 0.0, 0.0, 0.5)
    assert abs(sum(dist.values()) - 1) < 1e-3
    total = sum((a + b) * p for (a, b), p in dist.items())
    assert 6.0 < total < 6.6            # 3 + 3 buts, + la prolongation
