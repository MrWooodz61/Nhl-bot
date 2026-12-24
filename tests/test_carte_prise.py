"""24 déc. : la carte d'un pari déjà pris garde les chiffres du moment de la mise."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import pytest
import ui

S = "Makai Lemon · moins de 3.5 attrapés"
B = pd.DataFrame([{"match": "HOU @ PHI", "selection": S, "cote": -132, "p_bot": 0.5883, "p_marche": 0.5438, "edge": 0.034, "mise": 10.0,
                   "statut": "En attente", "modele": ui.MODELE, "ajoute_le": "2026-12-24 14:04", "methode": "pinnacle"}])
C = pd.DataFrame([{"Match": "HOU @ PHI", "Sélection": S, "Marché": "Prop", "type": "prop", "stat": "player_receptions", "joueur": "Makai Lemon", "Cote": -139, "Cote min.": -106,
                   "Book": "bet365 (cote typique)", "p_bot": 0.53, "p_marche": 0.55, "Edge": -0.086, "edge_min": 1.03, "juge": "", "Jouable": None, "Cote mon site": None,
                   "Note": "pas de mise : Pinnacle n'a pas cette ligne, ou ce n'est pas le bon moment · Lemon : Questionable"}])


def test_figer():
    r = ui.figer(C, B).iloc[0]
    assert (r["pris_a"], r["Cote"], r["juge"], r["Note"]) == ("14:04", -132, "pinnacle", "Lemon : Questionable")
    assert (r["p_bot"], r["Edge"]) == (0.5883, 0.034) and ui._dec(r["Cote min."]) == pytest.approx(1.75, abs=0.006)
    assert C["p_bot"].iloc[0] == 0.53 and B["cote"].iloc[0] == -132                       # rien n'est modifié à la source


def test_carte(monkeypatch):
    vu = []
    monkeypatch.setattr(ui.st, "markdown", lambda t, **k: vu.append(t))
    ui.carte_pick(ui.figer(C, B).iloc[0].copy(), "bet365", "20:15", "🏈")
    h = vu[-1]
    assert "DÉJÀ PRIS À 14 H 04" in h and "Cote prise" in h and "1,76" in h and "1,75" in h and "+3.4%" in h and "Mise du bot" in h
    assert "pas de mise" not in h and "-8.6%" not in h and "JOUE-LE" not in h and "LBL_" not in h
    ui.carte_pick(C.iloc[0], "bet365", "20:15", "🏈")
    assert "Mise conseillée" in vu[-1] and "DÉJÀ PRIS" not in vu[-1] and "Meilleure" in vu[-1]
