"""23 déc. : pas de mise sur un joueur NBA qui a moins de 3 matchs avec sa nouvelle équipe."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import nba_props as n
import parallele
import ui


def _sj(*equipes):
    return pd.DataFrame({"equipe": list(equipes), "ordre": range(len(equipes))}).sample(frac=1, random_state=1)


def test_regle():
    f = n.nouvelle_equipe
    assert f(_sj(*["LAC"] * 8, "DEN", "DEN"), "DEN @ LAL") and not f(_sj(*["LAC"] * 7, "DEN", "DEN", "DEN"), "DEN @ LAL")
    assert not f(_sj(*["DEN"] * 5), "DEN @ LAL")                           # peu de matchs, mais jamais échangé
    assert f(_sj(*["LAC"] * 8, "DEN"), "DEN @ LAC")                        # affronte son ancienne équipe
    assert f(_sj(*["LAC"] * 8), "DEN @ LAL")                               # aucun match encore avec la nouvelle
    assert f(_sj("DEN", "DEN", "DEN", *["LAC"] * 5, "DEN"), "DEN @ LAL") is False    # revenu : il la connaît déjà
    assert not f(pd.DataFrame(), "A @ B") and not f(None, "A @ B")


def _d(sel, **k):
    return {"date": "2026-12-26", "match": "DEN @ LAL", "selection": sel, "cote": 110, "mise": 15.0, "statut": "En attente", **k}


def test_suivi_a_part_et_hors_limite_du_jour(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: None)
    vide = pd.DataFrame(columns=["date", "match", "selection", "statut", "note", "ajoute_le", "modele"])
    proches = [_d(f"P{i}") for i in range(9)]
    bk, ch = ui.ajouter_suivis(vide, proches, lambda r: True, auraient=[_d("A")], nouvelles=[_d("N")])
    assert ch and (bk["statut"] == "Suivi").all()                          # jamais « En attente » : aucune mise
    assert bk["note"].value_counts().to_dict() == {"suivi seulement, pas misé": ui.SUIVIS_PAR_JOUR, ui.NOTE_AURAIT: 1, ui.NOTE_NOUVELLE: 1}
    bk2, ch2 = ui.ajouter_suivis(bk, proches, lambda r: True, nouvelles=[_d("N")])
    assert not ch2 and len(bk2) == len(bk)                                 # pas de doublon au passage suivant
    g = {t: len(d) for t, _, d in ui.groupes_suivis(bk)}
    assert g == {"🚑 Joueur incertain": 0, "📏 Au-dessus du plafond": 0, "🔒 Cote estimée": 1, "🔀 Nouvelle équipe": 1, "🕰️ Ancienne méthode": 0, "🏟️ Paris de match": 0, "👀 Avantage trop petit": ui.SUIVIS_PAR_JOUR}


def test_affichage():
    from streamlit.testing.v1 import AppTest

    def app():
        import pandas as pd, ui
        b = pd.DataFrame([{"date": "2026-12-26", "match": "DEN @ LAL", "marche": "Prop", "selection": "X · plus de 1.5 passes", "cote": 110,
                           "mise": 15.0, "gain": g, "statut": s, "note": ui.NOTE_NOUVELLE} for s, g in (("Suivi", 0.0), ("Suivi · Gagné", 16.5))])
        ui.page_suivis(b, "🏀")
    at = AppTest.from_function(app, default_timeout=30).run()
    assert not at.exception
    t = " ".join(m.value for m in at.markdown)
    assert "🔀 Nouvelle équipe (1)" in t and "🔀 NOUVELLE ÉQUIPE · EN ATTENTE" in t and "nouvelle équipe (pas misés)" in t
