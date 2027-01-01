import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import ui


def _bk():
    n = [ui.NOTE_PLAFOND] * 12 + [ui.NOTE_AURAIT] * 2 + ["suivi seulement, pas misé", None]
    return pd.DataFrame({"statut": "Suivi", "date": "2026-12-23", "match": "A @ B", "marche": "Prop", "cote": 110, "mise": 10.0, "gain": 0.0,
                         "selection": [f"J{i} · plus de 1.5 passes" for i in range(16)], "note": n, "edge": [i / 100 for i in range(16)]})


def test_chaque_suivi_dans_un_seul_groupe_et_trie():
    b = _bk()
    g = ui.groupes_suivis(b)
    assert [len(d) for _, _, d in g] == [0, 12, 2, 0, 0, 0, 2]
    assert sorted(i for _, _, d in g for i in d.index) == list(b.index)
    assert all(d["edge"].is_monotonic_decreasing for _, _, d in g)
    assert [len(d) for _, _, d in ui.groupes_suivis(b.drop(columns=["note", "edge"]))] == [0, 0, 0, 0, 0, 0, 16]      # vieux fichiers


def test_page_complete():
    from streamlit.testing.v1 import AppTest

    def app():
        import pandas as pd, ui, test_groupes_suivis as t
        b = t._bk()
        ui.page_suivis(pd.concat([b, b.head(2).assign(statut="Suivi · Gagné", gain=11.0)], ignore_index=True), "🏀")
        ui.page_suivis(b.iloc[0:0], "🏀")
        ui.page_suivis(b.drop(columns=["note", "edge"]), "🥊")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    at = AppTest.from_function(app, default_timeout=30).run()
    assert not at.exception
    txt = " ".join(m.value for m in at.markdown)
    assert "Au-dessus du plafond (12)" in txt and "Cote estimée (2)" in txt and "Avantage trop petit (2)" in txt
    assert txt.count("📏 AU-DESSUS DU PLAFOND · EN ATTENTE") == 12 and txt.count("🔒 COTE ESTIMÉE · EN ATTENTE") == 2
    assert "📏 AU-DESSUS DU PLAFOND · GAGNÉ" in txt and "SUIVI (PAS MISÉ)" not in txt
    assert at.expander[0].label == "Voir les 2 autres"
