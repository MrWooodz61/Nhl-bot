import pandas as pd
import ui


def test_clv_avec_fermeture():
    df = pd.DataFrame({"cote": [150, -110], "p_fermeture": [0.42, 0.55]})
    m, pos, n = ui.clv(df)
    # 0.42 × 2.5 − 1 = +5 % ; 0.55 × 1.909 − 1 = +5 %
    assert n == 2 and pos == 2 and abs(m - 0.05) < 0.002


def test_clv_ancien_format_sans_fermeture():
    df = pd.DataFrame({"cote": [150], "cote_finale": [130]})
    m, pos, n = ui.clv(df)
    assert n == 1 and m > 0


def test_noter_fermeture(monkeypatch):
    import parallele
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    bk = pd.DataFrame({"match": ["A @ B", "A @ B", "C @ D"], "selection": ["x", "y", "z"], "cote": [120, 110, 100],
                       "statut": ["En attente", "Gagné", "Suivi"], "modele": [ui.MODELE] * 3})
    cand = pd.DataFrame({"Match": ["A @ B", "A @ B", "C @ D"], "Sélection": ["x", "y", "z"],
                         "p_marche": [0.47, 0.5, 0.51]})
    pas_commence = {"A @ B"}
    bk2, ch = ui.noter_fermeture(bk, cand, lambda r: r["match"] in pas_commence)
    assert ch
    assert bk2.loc[0, "p_fermeture"] == 0.47           # ouvert et pas commencé : noté
    assert pd.isna(bk2.loc[1, "p_fermeture"])         # déjà réglé : pas touché
    assert pd.isna(bk2.loc[2, "p_fermeture"])         # match commencé : la dernière valeur reste
    _, ch2 = ui.noter_fermeture(bk2, cand, lambda r: r["match"] in pas_commence)
    assert not ch2                                     # rien de nouveau : pas d'écriture inutile


def test_visiteur_ne_touche_rien(monkeypatch):
    import parallele
    monkeypatch.setattr(parallele, "lecture_seule", lambda: True)
    bk = pd.DataFrame({"match": ["A"], "selection": ["x"], "cote": [100], "statut": ["En attente"]})
    cand = pd.DataFrame({"Match": ["A"], "Sélection": ["x"], "p_marche": [0.5]})
    assert ui.noter_fermeture(bk, cand, lambda r: True)[1] is False
