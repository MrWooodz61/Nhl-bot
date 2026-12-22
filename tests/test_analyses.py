from datetime import datetime
import pandas as pd
import ui


def _cand():
    return pd.DataFrame({"type": ["prop", "prop", "equipe"], "Book": ["bet365", "bet365 (cote typique)", "bet365"],
                         "Match": ["A", "A", "B"], "Sélection": ["x", "y", "z"]})


def test_compter():
    r = ui.compter_analyse("NBA", _cand(), _cand().iloc[:1], datetime(2026, 12, 22, 19, 5))
    assert r == {"heure": "2026-12-22 19:05", "jour": "2026-12-22", "sport": "NBA", "lignes": 3, "props": 2,
                 "matchs": 1, "vraie_cote": 2, "passent": 1}


def test_noter_robot_et_visiteur(monkeypatch):
    import parallele
    stock = {}
    lire = lambda f: (stock.get(f, pd.DataFrame()), "sha")
    def ecrire(f, df, sha):
        stock[f] = df.reset_index(drop=True); return True
    monkeypatch.setattr(parallele, "lecture_seule", lambda: True)
    assert not ui.noter_analyse("LNH", _cand(), pd.DataFrame(), lire, ecrire)      # visiteur : rien écrit
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    assert ui.noter_analyse("LNH", _cand(), pd.DataFrame(), lire, ecrire, datetime(2026, 12, 22, 8, 3))
    assert ui.noter_analyse("LNH", _cand().iloc[:2], _cand().iloc[:1], lire, ecrire, datetime(2026, 12, 22, 11, 2))
    t = ui.resume_analyses(stock[ui.FICHIER_ANALYSES], "2026-12-22")
    assert t.iloc[0]["Passages"] == 2 and t.iloc[0]["Lignes regardées"] == 2 and t.iloc[0]["Max de la journée"] == 3
    assert t.iloc[0]["Passent les règles"] == 1 and t.iloc[0]["Dernier"] == "11:02"


def test_erreur_ne_plante_pas(monkeypatch):
    import parallele
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    def boum(f): raise RuntimeError("réseau")
    assert ui.noter_analyse("NFL", _cand(), None, boum, lambda *a: True) is False
