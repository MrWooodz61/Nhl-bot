import ui


def test_notif_regroupee_par_match():
    dec = lambda c: (1 + 100 / -float(c)) if float(c) < 0 else (1 + float(c) / 100)
    ajouts = [{"match": "SAC @ ORL", "selection": "A · moins de 4.5 rebonds", "cote": -120, "mise": 10},
              {"match": "PHI @ CHA", "selection": "LeBron · plus de 6.5 passes", "cote": 125, "mise": 5},
              {"match": "SAC @ ORL", "selection": "B · moins de 1.5 passes", "cote": 110, "mise": 10}]
    assert ui.lignes_notif(ajouts, dec) == [
        "▶ SAC @ ORL",
        "• A · moins de 4.5 rebonds · cote 1.83 sur bet365 · 10 $",
        "• B · moins de 1.5 passes · cote 2.10 sur bet365 · 10 $",
        "",
        "▶ PHI @ CHA",
        "• LeBron · plus de 6.5 passes · cote 2.25 sur bet365 · 5 $"]
