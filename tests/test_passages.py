import pandas as pd
import ui
import robot


def _df(heures):
    return pd.DataFrame([{"heure": f"2026-12-22 {h}", "jour": "2026-12-22", "sport": "LNH", "lignes": 10 + i, "props": 5,
                          "matchs": 5 + i, "vraie_cote": 0, "passent": 0} for i, h in enumerate(heures)])


def test_reveils_de_la_meme_heure_fixe_comptes_une_fois():
    t = ui.resume_analyses(_df(["02:04", "02:11", "08:08", "08:11", "11:02", "11:04", "11:11"]), "2026-12-22")
    assert t.iloc[0]["Passages"] == 3
    assert t.iloc[0]["Dernier"] == "11:11" and t.iloc[0]["Lignes regardées"] == 16


def test_passages_avant_match_restent_separes():
    t = ui.resume_analyses(_df(["17:03", "17:11", "18:32", "18:42"]), "2026-12-22")
    assert t.iloc[0]["Passages"] == 3


def test_memes_heures_que_le_robot():
    assert set(ui.HEURES_PASSAGE) == set(robot.HEURES_FIXES)
