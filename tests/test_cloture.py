"""24 déc. : chaque pari comparé à la dernière cote de Pinnacle (cloture.py), et son tableau dans le Bilan."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime
import pandas as pd
import pytest
import cloture as K
import memoire, oddspapi, ui

DEB = "2026-12-23T01:00:00.000Z"        # 22 déc., 20 h à Montréal
MAR = [{"marketId": i, "marketType": t, "handicap": l, "period": p, "playerProp": t.startswith("player"),
        "outcomes": [{"outcomeId": i * 10 + n, "outcomeName": x} for n, x in enumerate(o)]} for i, t, l, p, o in (
    (1, "moneyline", 0, "result", "12"), (2, "totals", 5.5, "result", ("Over", "Under")), (3, "spreads", -1.5, "result", "12"),
    (4, "playertotals-shotsongoal", 2.5, "fulltime", ("Over", "Under")), (5, "totals", 1.5, "p1", ("Over", "Under")),
    (6, "playertotals-points", 0.5, "result", ("Over", "Under")))]


def _h(*prix):
    return [{"createdAt": q, "price": p, "active": a} for q, p, a in prix]


def _data(**modif):
    f = lambda p: _h(("2026-12-22T15:00:00Z", 9.0, True), ("2026-12-23T00:55:00Z", p, True), ("2026-12-23T01:20:00Z", 1.01, True))   # 1,01 = en direct
    m = {"1": {10: {"0": f(1.80)}, 11: {"0": f(2.10)}}, "2": {20: {"0": f(1.95)}, 21: {"0": f(1.91)}}, "3": {30: {"0": f(2.6)}, 31: {"0": f(1.55)}},
         "4": {40: {"77": f(2.2), "78": f(1.5)}, 41: {"77": f(1.7), "78": f(2.6)}},
         "6": {60: {"77": _h(("2026-12-22T15:00:00Z", 1.9, True), ("2026-12-23T00:30:00Z", 1.9, False))}, 61: {"77": f(1.9)}}, **modif}
    return {"bookmakers": {"pinnacle": {"markets": {k: {"outcomes": {str(o): {"players": p} for o, p in v.items()}} for k, v in m.items()}}}}


@pytest.fixture
def dossier(tmp_path, monkeypatch):
    K.ecrire_csv(tmp_path, K.F_MATCHS, ["sport", "fixture", "dom", "vis", "debut"],
                 [{"sport": "LNH", "fixture": "f1", "dom": "Tampa Bay Lightning", "vis": "St. Louis Blues", "debut": DEB}])
    K.ecrire_csv(tmp_path, K.F_NUM, ["sport", "numero", "nom"], [{"sport": "LNH", "numero": 77.0, "nom": "Byfield, Quinton"},
                 {"sport": "LNH", "numero": 78, "nom": "Suzuki, Nick"}, {"sport": "NBA", "numero": 77, "nom": "Suzuki, Nick"}])
    b = [("équipe", "Gagnant", "STL", "", "", "Gagné"), ("équipe", "Total", "Plus de 5.5", 5.5, "", "Perdu"), ("équipe", "Puck line", "STL +1.5", 1.5, "", "Suivi · Gagné"),
         ("prop", "shots_on_goal", "Quinton Byfield plus de 2.5", 2.5, "Quinton Byfield", "Perdu"), ("prop", "shots_on_goal", "Nicholas Suzuki moins de 2.5", 2.5, "Nicholas Suzuki", "Suivi · Perdu"),
         ("prop", "points_1plus", "Quinton Byfield plus de 0.5", 0.5, "Quinton Byfield", "Perdu"), ("prop", "shots_on_goal", "Paul Absent plus de 2.5", 2.5, "Paul Absent", "Perdu"),
         ("équipe", "Total", "Moins de 6.5", 6.5, "", "Retiré")]
    K.ecrire_csv(tmp_path, "bankroll_lnh.csv", ["date", "match", "type", "marche", "selection", "point", "joueur", "cote", "statut"],
                 [dict(zip(("date", "match", "type", "marche", "selection", "point", "joueur", "statut"), ("2026-12-22", "STL @ TBL", *x)), cote=110) for x in b]
                 + [{"date": "2026-12-20", "match": "STL @ TBL", "selection": "vieux"}, {"date": "2026-12-24", "match": "STL @ TBL", "selection": "ce soir"}])
    appels = []
    monkeypatch.setattr(K.time, "sleep", lambda s: None)
    monkeypatch.setattr(K, "demander", lambda c, ch, **p: appels.append((ch, p)) or (200, MAR if ch == "markets" else _data()))
    return tmp_path, appels


Q = datetime(2026, 12, 24, 8, 37, tzinfo=K.ET)


def test_cotes_finales(dossier):
    d, appels = dossier
    avant = open(d / "bankroll_lnh.csv").read()
    assert K.noter("k", d, Q) == 7
    assert [a[0] for a in appels] == ["markets", "historical-odds"] and appels[1][1] == {"fixtureId": "f1", "bookmakers": "pinnacle"}
    r = {x["selection"]: x for x in K.lire_csv(d, K.F_CLO)}
    j = lambda a, b: pytest.approx(K.sans_marge(1 / a, 1 / b, "LNH"), abs=1e-3)
    assert float(r["STL"]["p_pinnacle"]) == j(2.10, 1.80)                                   # le visiteur, dernière cote AVANT le match
    assert float(r["Plus de 5.5"]["p_pinnacle"]) == j(1.95, 1.91)
    assert float(r["STL +1.5"]["p_pinnacle"]) == j(1.55, 2.6)                               # ligne -1,5 du domicile = +1,5 du visiteur
    assert float(r["Quinton Byfield plus de 2.5"]["p_pinnacle"]) == j(2.2, 1.7)
    assert float(r["Nicholas Suzuki moins de 2.5"]["p_pinnacle"]) == j(2.6, 1.5)             # Nick / Nicholas
    assert r["Quinton Byfield plus de 0.5"]["p_pinnacle"] == "" and "plus cette ligne" in r["Quinton Byfield plus de 0.5"]["etat"]    # prix retiré
    assert r["Paul Absent plus de 2.5"]["etat"] == "joueur absent chez Pinnacle"
    assert K.noter("k", d, Q) == 0 and len(appels) == 2                                      # déjà fait : aucune demande de plus
    assert open(d / "bankroll_lnh.csv").read() == avant                                      # la bankroll n'est jamais touchée


def test_match_introuvable_ou_panne(dossier, monkeypatch):
    d, appels = dossier
    monkeypatch.setattr(K, "demander", lambda c, ch, **p: (200, MAR) if ch == "markets" else (500, None))
    assert K.noter("k", d, Q) == 0 and not (d / K.F_CLO).exists()                            # on réessaiera demain
    assert K.noter("k", d, Q.replace(day=28)) == 7                                           # après 5 jours, on arrête d'essayer
    assert {x["etat"] for x in K.lire_csv(d, K.F_CLO)} == {"pas de réponse"}
    os.remove(d / K.F_CLO); os.remove(d / K.F_MATCHS)
    assert K.noter("k", d, Q) == 0 and K.noter("k", d, Q.replace(day=28)) == 7


def test_equipes_completes():
    assert {k: len(v) for k, v in K.EQUIPES.items()} == {"NBA": 30, "LNH": 33, "NFL": 32}     # LNH : l'Utah a deux noms possibles
    assert K.abrevs("NBA", "Portland Trail Blazers") == {"POR"} and K.abrevs("LNH", "Montréal Canadiens") == {"MTL"} and K.abrevs("LNH", "Vegas Golden Knights") == {"VGK"}


def test_noter_matchs(monkeypatch):
    f = {}
    monkeypatch.setattr(memoire, "lire", lambda n: (f.get(n, pd.DataFrame()), "s" if n in f else None))
    monkeypatch.setattr(memoire, "ecrire", lambda n, df, s: f.__setitem__(n, df))
    m = {"f1": ("A @ B", "Boston Celtics", "Miami Heat", DEB), "f2": ("?", None, "X", DEB)}
    assert oddspapi.noter_matchs("NBA", m) == 1 and oddspapi.noter_matchs("NBA", m) == 0
    assert oddspapi.noter_matchs("NBA", {"f1": (*m["f1"][:3], "2026-12-23T03:00:00.000Z")}) == 1                 # match déplacé : remis à jour
    assert f[oddspapi.FICHIER_MATCHS]["debut"].tolist() == ["2026-12-23T03:00:00.000Z"]
    f[oddspapi.FICHIER_MATCHS] = pd.DataFrame({"autre": [1]})
    assert oddspapi.noter_matchs("NBA", m) == 0 and list(f[oddspapi.FICHIER_MATCHS].columns) == ["autre"]         # fichier illisible : on n'écrase rien


def _bk(n, p, **k):
    b = pd.DataFrame([{"sport": "🏀 NBA", "date": "2026-12-26", "match": "A @ B", "selection": f"S{i}", "cote": 110 if i % 2 else 100, "statut": "Gagné", **k} for i in range(n)])
    return b, pd.DataFrame([{"sport": "NBA", "date": "2026-12-26", "match": "A @ B", "selection": f"S{i}", "p_pinnacle": p} for i in range(n)])


def test_tableau_du_bilan():
    b, c = _bk(100, 0.52, methode="pinnacle")
    r = ui.contre_pinnacle(b, c)
    assert [(x["groupe"], x["sport"], x["n"]) for x in r] == [("Misés", "🏀 NBA", 100), ("Choisis par Pinnacle", "🏀 NBA", 100)]
    assert r[0]["moyenne"] == pytest.approx(0.52 * 2.05 - 1) and ui.verdict_pinnacle(r[0]) == "✅ Bon signe"
    assert "Trop tôt" in ui.verdict_pinnacle({**r[0], "n": 99}) and ui.verdict_pinnacle(ui.contre_pinnacle(*_bk(100, 0.45))[0]) == "❌ Mauvais signe"
    assert ui.contre_pinnacle(b.assign(statut="Suivi · Perdu"), c)[0]["groupe"] == "Choisis par Pinnacle"
    assert ui.contre_pinnacle(b, c.assign(p_pinnacle=None)) == [] and ui.contre_pinnacle(b, pd.DataFrame()) == [] and ui.contre_pinnacle(pd.DataFrame(), c) == []


def test_affichage():
    from streamlit.testing.v1 import AppTest

    def app():
        import pandas as pd, ui, test_cloture as t
        ui.afficher_contre_pinnacle(*t._bk(3, 0.52, methode="les deux"))
        ui.afficher_contre_pinnacle(pd.DataFrame(), pd.DataFrame())
    at = AppTest.from_function(app, default_timeout=30).run()
    assert not at.exception and len(at.dataframe) == 1 and "Trop tôt" in at.dataframe[0].value["Verdict"].iloc[0]
