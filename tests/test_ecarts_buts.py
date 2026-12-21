"""Écarts bet365 (désactivés tant que non vérifiés) et buts prévus LNH."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import oddspapi


def _lst(h_dom=-1.5, p1=2.05, p2=1.72):
    # convention OddsPapi (vérifiée le 21 déc.) : même handicap (celui du domicile) pour les deux côtés
    l = [dict(type="spreads", periode="result", ligne=h_dom, prop=False, issue="1", joueur=None, prix=p1, principale=False),
         dict(type="spreads", periode="result", ligne=h_dom, prop=False, issue="2", joueur=None, prix=p2, principale=False),
         dict(type="spreads", periode="result", ligne=-2.5, prop=False, issue="1", joueur=None, prix=3.1, principale=False),
         dict(type="totals", periode="result", ligne=6.5, prop=False, issue="Over", joueur=None, prix=1.90, principale=True)]
    return [{"noms": ("Dallas Stars", "Calgary Flames"), "prix": {}, "lignes": l, "jour": ""}]


D, V = "Dallas Stars", "Calgary Flames"


def test_ecart_active():
    assert oddspapi.ECARTS_BET365 is True


def test_ecart_bon_cote():
    assert oddspapi.cote_ecart(_lst(), D, V, True, -1.5) == 105      # DAL −1,5 à 2,05
    assert oddspapi.cote_ecart(_lst(), D, V, False, 1.5) == -139     # CGY +1,5 à 1,72


def test_ecart_refuse_si_douteux():
    assert oddspapi.cote_ecart(_lst(), D, V, True, 1.5) is None       # DAL +1,5 : pas dans les données
    assert oddspapi.cote_ecart(_lst(), D, V, True, -2.5) is None      # un seul côté à −2,5 -> refusé
    assert oddspapi.cote_ecart(_lst(p1=3.0, p2=3.0), D, V, True, -1.5) is None   # pas un vrai marché (somme 0,67)
    assert oddspapi.cote_ecart(_lst(), "Autre", "Match", True, -1.5) is None
    assert oddspapi.cote_ecart(_lst(), V, D, True, -1.5) is None      # domicile inversé -> refusé


def test_ecart_desactivable(monkeypatch):
    monkeypatch.setattr(oddspapi, "ECARTS_BET365", False)
    assert oddspapi.cote_ecart(_lst(), D, V, True, -1.5) is None


def test_total_inchange():
    assert oddspapi.cote_total(_lst(), D, V, True, 6.5) == -111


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


def test_deux_lectures_bet365_par_jour():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Toronto")
    a = oddspapi.periode_lecture(datetime(2026, 12, 21, 13, 30, tzinfo=tz))
    b = oddspapi.periode_lecture(datetime(2026, 12, 21, 17, 59, tzinfo=tz))
    c = oddspapi.periode_lecture(datetime(2026, 12, 21, 18, 25, tzinfo=tz))
    d = oddspapi.periode_lecture(datetime(2026, 12, 21, 23, 40, tzinfo=tz))
    assert a == b != c == d                                   # midi-18 h : une lecture ; 18 h et + : une autre
    assert oddspapi.periode_lecture(datetime(2026, 12, 22, 13, 0, tzinfo=tz)) != a   # nouveau jour
    # Pinnacle : une seule lecture par jour
    assert oddspapi.periode_lecture(datetime(2026, 12, 21, 13, 0, tzinfo=tz), "pinnacle") == \
           oddspapi.periode_lecture(datetime(2026, 12, 21, 19, 0, tzinfo=tz), "pinnacle")
