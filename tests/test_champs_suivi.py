"""Enregistrement de l'avantage et des chances avec chaque pari/suivi (aucune décision changée)."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui, parallele


def test_champs_vraie_cote():
    r = pd.Series({"p_marche": 0.512345, "p_bot": 0.55, "Edge": 0.0412, "Book": "bet365"})
    c = ui.champs_suivi(r)
    assert c == {"p_marche": 0.5123, "p_bot": 0.55, "edge": 0.0412, "source_cote": "bet365", "version_code": "4.1",
                 "lu_bet365": None}


def test_champs_cote_estimee_et_manquants():
    c = ui.champs_suivi(pd.Series({"p_bot": float("nan"), "Edge": None, "Book": "bet365 (cote typique)"}))
    assert c["source_cote"] == "estimée" and c["p_bot"] is None and c["edge"] is None and c["p_marche"] is None


def test_suivi_garde_les_champs(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: False)
    bk = pd.DataFrame([{"date": "2026-12-01", "match": "X @ Y", "selection": "Y", "statut": "Gagné", "modele": ui.MODELE}])
    d = {"date": "2026-12-21", "match": "A @ B", "selection": "B", "marche": "Vainqueur", "cote": 120, "mise": 10.0,
         "statut": "En attente", "gain": 0.0, **ui.champs_suivi(pd.Series({"p_bot": 0.5, "Edge": 0.02, "Book": "bet365"}))}
    bk2, ch = ui.ajouter_suivis(bk, [d], lambda r: True)
    nouv = bk2[bk2["match"] == "A @ B"].iloc[0]
    assert ch and nouv["edge"] == 0.02 and nouv["source_cote"] == "bet365"
    assert pd.isna(bk2[bk2["match"] == "X @ Y"].iloc[0]["edge"])          # ancienne ligne intacte, juste vide
