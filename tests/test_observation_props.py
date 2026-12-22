"""22 déc. : observation des props NBA/NFL (aucun effet sur les paris)."""
import pandas as pd

import compare_props as cp
import equipes


def test_nb_avis():
    assert cp.nb_avis(["ballybet", "unibet", "betparx", "draftkings", "draftkings_pick6", "prizepicks", "betrivers"]) == 3


def test_observer_prop():
    l = lambda issue, prix: {"type": "playertotals-assists", "prop": True, "joueur": "Topic, Nikola", "ligne": 2.5,
                             "issue": issue, "prix": prix}
    b = [{"noms": ("Oklahoma City Thunder", "Detroit Pistons"), "lignes": [l("Over", 2.0), l("Under", 1.8)], "jour": ""}]
    av = pd.DataFrame([{"vis": "DET", "dom": "OKC", "nom_vis": "Detroit Pistons", "nom_dom": "Oklahoma City Thunder"}])
    g = pd.DataFrame([{"book": "draftkings", "plus": 110, "moins": -130}, {"book": "unibet", "plus": 105, "moins": None}])
    o = equipes.observer_prop(b, av, "DET @ OKC", "Nikola Topic", "player_assists", 2.5, g, .45)
    assert (o["bet365_plus"], o["bet365_moins"], o["n_sites"], o["n_avis"]) == (100, -125, 2, 2)
    assert equipes.observer_prop([], av, "DET @ OKC", "Nikola Topic", "player_assists", 2.5, g, .45)["bet365_plus"] is None
    assert equipes.observer_prop(b, None, "DET @ OKC", "X", "player_assists", 2.5, g, .45) is None     # jamais de plantage


def test_noter_garde_les_cotes_bet365(monkeypatch):
    import parallele
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    F = {}
    lire = lambda f: (F.get(f, pd.DataFrame()), "s")
    ecrire = lambda f, d, s: F.__setitem__(f, d) or True
    o = {"match": "A @ B", "joueur": "J", "stat": "player_points", "ligne": 6.5, "n_sites": 3, "n_avis": 2, "p_plus": .5}
    assert cp.noter_observation("NBA", [{**o, "bet365_plus": 110, "bet365_moins": None}], "2026-12-22", "17:05", lire, ecrire)
    assert cp.noter_observation("NBA", [{**o, "bet365_plus": None, "bet365_moins": None}], "2026-12-22", "20:05", lire, ecrire)
    d = F["compare_props_nba_2026-12-22.csv"]
    assert len(d) == 1 and d.heure[0] == "20:05" and d.bet365_plus[0] == 110 and pd.isna(d.bet365_moins[0])
    monkeypatch.setattr(parallele, "lecture_seule", lambda: True)
    assert not cp.noter_observation("NBA", [o], "2026-12-23", "17:05", lire, ecrire) and len(F) == 1
