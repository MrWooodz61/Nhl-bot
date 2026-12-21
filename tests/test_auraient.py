"""Mode strict : les paris refusés seulement à cause de la cote estimée sont enregistrés en suivi « aurait été misé »."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui, parallele


def _cand():
    c = pd.DataFrame([
        # match, cote estimée, edge 6 % -> aurait été misé
        dict(Match="A @ B", Sélection="B", Cote=120, Book="bet365 (cote typique)", type="équipe", Edge=0.06, joueur=None),
        # même match, autre côté : 1 seul pari de match par match
        dict(Match="A @ B", Sélection="Plus de 6.5", Cote=110, Book="bet365 (cote typique)", type="équipe", Edge=0.04, joueur=None),
        # prop estimée à 4 % : le mode B exige 5 % -> non
        dict(Match="C @ D", Sélection="X plus de 2.5", Cote=150, Book="bet365 (cote typique)", type="prop", Edge=0.04, joueur="X"),
        # prop estimée à 7 % -> oui
        dict(Match="C @ D", Sélection="Y plus de 1.5", Cote=150, Book="bet365 (cote typique)", type="prop", Edge=0.07, joueur="Y"),
        # edge 15 % : trop beau -> non
        dict(Match="E @ F", Sélection="F", Cote=200, Book="bet365 (cote typique)", type="équipe", Edge=0.15, joueur=None),
        # cote hors bornes -> non
        dict(Match="G @ H", Sélection="H", Cote=400, Book="bet365 (cote typique)", type="équipe", Edge=0.05, joueur=None),
        # vraie cote bet365 : c'est un vrai pari, pas un « aurait »
        dict(Match="I @ J", Sélection="J", Cote=130, Book="bet365", type="équipe", Edge=0.05, joueur=None),
        # attend les gardiens -> non
        dict(Match="K @ L", Sélection="L", Cote=130, Book="bet365 (cote typique)", type="équipe", Edge=0.05, joueur=None),
    ])
    c["edge_min"] = ui.seuils_edge(c, [0.03] * len(c))
    c["_exclu"] = c["Match"] == "K @ L"
    return c


def test_selection_aurait_ete_mise(monkeypatch):
    monkeypatch.setattr(ui, "mode_cotes", lambda: "A")
    c = _cand()
    top = c[c["Book"] == "bet365"]
    a = ui.auraient_ete_mises(c, top, -200, 250, 0.12)
    assert set(a["Sélection"]) == {"B", "Y plus de 1.5"}


def test_rien_en_mode_B(monkeypatch):
    monkeypatch.setattr(ui, "mode_cotes", lambda: "B")
    assert ui.auraient_ete_mises(_cand(), pd.DataFrame(), -200, 250, 0.12).empty


def _ligne(m, s, mise=25.0):
    return {"date": "2026-12-21", "match": m, "selection": s, "marche": "Vainqueur", "cote": 120, "mise": mise,
            "statut": "En attente", "gain": 0.0}


def test_sans_limite_et_vraie_mise(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: False)
    bk = pd.DataFrame(columns=["date", "match", "selection", "statut", "modele", "ajoute_le", "note"])
    aur = [_ligne(f"M{i}", "X", 25.0) for i in range(8)]                 # 8 > limite de 5
    proches = [_ligne(f"P{i}", "Y") for i in range(7)]
    bk2, ch = ui.ajouter_suivis(bk, proches, lambda r: True, auraient=aur)
    a = bk2[bk2["note"] == ui.NOTE_AURAIT]
    assert ch and len(a) == 8 and (a["mise"] == 25.0).all()                # toutes, avec la mise du bot
    assert (bk2["note"] != ui.NOTE_AURAIT).sum() == ui.SUIVIS_PAR_JOUR     # les « proches » gardent leur limite
    assert bk2["statut"].eq("Suivi").all()                                 # jamais un vrai pari


def test_pas_compte_dans_la_bankroll():
    bk = pd.DataFrame([dict(_ligne("M", "X"), statut="Suivi · Gagné", note=ui.NOTE_AURAIT, gain=30.0)])
    assert ui.sans_suivis(bk).empty
