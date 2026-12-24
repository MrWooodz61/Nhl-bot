"""Onglet Matchs : toutes les cotes des paris de match, avec l'état (misé / proche)."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui


def _cand():
    L = lambda m, s, c, b, p, e, t="équipe": dict(Match="TOR @ MTL", type=t, Marché=m, Sélection=s, Cote=c, Book=b, p_bot=p, Edge=e)
    return pd.DataFrame([L("Total", "Plus de 6.5", -105, "bet365", 0.47, -0.08),
                         L("Gagnant", "MTL", 110, "bet365", 0.49, 0.029),
                         L("Gagnant", "TOR", -130, "bet365", 0.51, -0.097),
                         L("Puck line", "MTL +1.5", -222, "bet365 (cote typique)", 0.70, 0.015),
                         L("points", "Suzuki plus de 0.5", -150, "bet365", 0.7, 0.16, "prop")])


def test_tableau_par_match():
    top = pd.DataFrame([{"Match": "TOR @ MTL", "Sélection": "MTL"}])
    t = ui.tableau_matchs(_cand(), top)
    df = t["TOR @ MTL"]
    assert len(df) == 4                                   # pas les props
    assert list(df["Pari"])[:2] == ["Gagnant · MTL", "Gagnant · TOR"]       # vainqueur d'abord
    mtl = df[df["Pari"] == "Gagnant · MTL"].iloc[0]
    assert mtl[""] == "✅ misé" and mtl["Cote bet365"] == "2,10" and mtl["Avantage"] == "+2,9%"
    pl = df[df["Pari"] == "Puck line · MTL +1.5"].iloc[0]
    assert pl[""] == "👀 proche" and pl["Cote bet365"].endswith("(estimée)")
    assert df[df["Pari"] == "Total · Plus de 6.5"].iloc[0][""] == ""


def test_vide():
    assert ui.tableau_matchs(pd.DataFrame(), pd.DataFrame()) == {}
    assert ui.tableau_matchs(_cand()[_cand()["type"] == "prop"], None) == {}


def test_sauvegarde_robot_et_lecture_telephone(monkeypatch):
    import parallele
    disque = {}
    lire = lambda f: (disque.get(f, pd.DataFrame()), "sha")
    def ecrire(f, df, sha):
        disque[f] = df.copy(); return True
    calls = []
    monkeypatch.setattr(ui, "afficher_matchs", lambda df, sport=None: calls.append(df))
    top = pd.DataFrame([{"Match": "TOR @ MTL", "Sélection": "MTL"}])
    # robot : il a les cotes -> il sauvegarde
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    ui.onglet_matchs(_cand(), top, {"TOR @ MTL": "Buts prévus"}, {"TOR @ MTL": "19:00"}, lire, ecrire, "m.csv", "2026-12-21")
    assert len(disque["m.csv"]) == 4 and "maj" in disque["m.csv"]
    # même contenu : pas de nouvelle écriture
    disque["m.csv"] = disque["m.csv"].assign(maj="00:00")
    ui.onglet_matchs(_cand(), top, {"TOR @ MTL": "Buts prévus"}, {"TOR @ MTL": "19:00"}, lire, ecrire, "m.csv", "2026-12-21")
    assert (disque["m.csv"]["maj"] == "00:00").all()
    # téléphone (lecture) sans cotes : affiche la version sauvegardée du jour
    monkeypatch.setattr(parallele, "lecture_seule", lambda: True)
    ui.onglet_matchs(pd.DataFrame(), None, None, None, lire, ecrire, "m.csv", "2026-12-21")
    assert len(calls[-1]) == 4 and set(calls[-1]["match"]) == {"TOR @ MTL"}
    # le lendemain : rien d'affiché (pas de vieille version)
    n = len(calls)
    ui.onglet_matchs(pd.DataFrame(), None, None, None, lire, ecrire, "m.csv", "2026-12-22")
    assert len(calls) == n
