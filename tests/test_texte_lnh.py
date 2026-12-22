import ui


def test_props_lnh_en_clair():
    t = ui.texte_pari
    assert t("points_1plus", "Bryan Rust plus de 0.5") == "Bryan Rust · 1 point ou plus (but ou passe)"
    assert t("points_1plus", "Bryan Rust plus de 1.5") == "Bryan Rust · 2 points ou plus (plus de 1.5)"
    assert t("shots_on_goal", "Bobby McMann plus de 2.5") == "Bobby McMann · 3 tirs au but ou plus (plus de 2.5)"
    assert t("player_shots_on_goal", "X Y plus de 0.5") == "X Y · 1 tir au but ou plus"
    assert t("goalie_saves", "A B plus de 25.5") == "A B · 26 arrêts ou plus (plus de 25.5)"
    assert t("goalie_saves", "A B plus de 25") == "A B · plus de 25 arrêts"


def test_autres_paris_inchanges():
    for m, s in (("Gagnant", "STL"), ("Puck line", "STL +1.5"), ("Total", "Plus de 6.5"),
                 ("Prop", "RJ Barrett · moins de 22.5 points"), ("nan", "nan")):
        assert ui.texte_pari(m, s) == s


def test_notif_lnh():
    dec = lambda c: 1 + c / 100
    a = [{"match": "CGY @ DAL", "marche": "points_1plus", "selection": "Simon Nemec plus de 0.5", "cote": 150, "mise": 5}]
    assert ui.lignes_notif(a, dec)[1] == "• Simon Nemec · 1 point ou plus (but ou passe) · cote 2.50 sur bet365 · 5 $"
    assert a[0]["selection"] == "Simon Nemec plus de 0.5"      # le texte enregistré ne change pas
