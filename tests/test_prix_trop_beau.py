import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import oddspapi, ui


def _lst(*lignes):
    j = oddspapi._aujourdhui()
    return [{"noms": ("Washington Wizards", "Toronto Raptors"), "prix": {}, "jour": j, "lignes": [
        {"type": t, "periode": per, "ligne": None, "prop": True, "issue": i, "joueur": "Graves, Allen", "prix": p,
         "principale": False} for t, per, i, p in lignes]}]


def _c(l):
    return oddspapi.cote_prop(l, "Washington Wizards", "Toronto Raptors", "Allen Graves", "player_points", True, 9.5)


def test_prop_d_un_quart_ignoree():
    assert _c(_lst(("players-points", "p1", "10+", 23.0))) is None
    assert _c(_lst(("players-points", "p1", "10+", 23.0), ("players-points", "result", "10+", 1.9))) == -111


def test_graves_refuse_et_paris_normaux_gardes():
    assert ui.cote_trop_belle(210, 0.371)
    assert not ui.cote_trop_belle(160, 0.371)
    assert not ui.cote_trop_belle(-127, 0.5811)
    assert not ui.cote_trop_belle(185, 0.324)
    now = datetime.now(ZoneInfo("America/Toronto"))
    d = {"source_cote": "bet365", "cote": 210, "p_marche": 0.371, "lu_bet365": now.isoformat()}
    assert not ui.prix_verifiable(d)
    assert ui.prix_verifiable({**d, "cote": 160})
    c = pd.DataFrame({"Book": ["bet365", "bet365"], "Cote": [210, 160], "p_marche": [0.371, 0.371]})
    assert ui.cote_perimee(c, 5).tolist() == [True, False]


def test_prix_inactif_ignore(monkeypatch):
    j = datetime.now(ZoneInfo("America/Toronto")).replace(hour=19).isoformat()
    monkeypatch.setattr(oddspapi, "_ligue", lambda *a: (1, "NBA"))
    monkeypatch.setattr(oddspapi, "_marches", lambda c: {7: {"marketType": "moneyline", "period": "result", "outcomes": [
        {"outcomeId": 1, "outcomeName": "1"}, {"outcomeId": 2, "outcomeName": "2"}]}})
    monkeypatch.setattr(oddspapi, "_matchs", lambda *a: {"f": ("A @ B", "B", "A", j)})
    monkeypatch.setattr(oddspapi, "_get", lambda *a, **k: [{"fixtureId": "f", "bookmakerOdds": {"bet365": {"markets": {"7": {
        "outcomes": {"1": {"players": {"0": {"price": 2.0, "active": False}}},
                     "2": {"players": {"0": {"price": 1.8, "active": True}}}}}}}}}])
    f = getattr(oddspapi._gagnants, "__wrapped__", oddspapi._gagnants)
    assert f("k", "NBA", "test-inactif")[0]["prix"] == {"A": 1.8}
