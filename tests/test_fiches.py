import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import pytest
import fiches


def _feuilles():
    """12 matchs DAL (Alpha part toujours, Banc jamais, Demi 1 fois sur 2) puis Neuf arrive de LAC."""
    l = []
    for g in range(12):
        demi = ["Demi", "S5"] if g % 2 else ["S5", "Demi"]
        for i, j in enumerate(["Alpha", "S2", "S3", "S4", *demi, "Banc Jr."] + (["Neuf"] if g >= 10 else [])):
            l.append({"match_id": 100 + g, "equipe": "DAL", "joueur": j, "MIN": 30.0 if i < 5 else 10.0 + g})
        if g < 10:
            l.append({"match_id": 200 + g, "equipe": "LAC", "joueur": "Neuf", "MIN": 28.0})
        l.append({"match_id": 300 + g, "equipe": "SAC", "joueur": "Alpha", "MIN": 5.0})      # homonyme, autre équipe
    return pd.DataFrame(l)


@pytest.fixture(autouse=True)
def memoire_(monkeypatch):
    import memoire
    monkeypatch.setattr(fiches, "_MEM", {})
    monkeypatch.setattr(memoire, "lire", lambda f: (_feuilles() if f == "cache_joueurs_nba.csv" else pd.DataFrame(), "x"))


def _r(j, match="DAL @ BOS", **k):
    return pd.Series({"match": match, "selection": f"{j} · plus de 1.5 passes", "joueur": j, "statut": "Suivi", **k})


def test_roles():
    f = lambda j: fiches.role_html("NBA", _r(j))
    assert "⭐ Titulaire · 30 min par match (30 à 30)<" in f("Alpha")
    assert "🪑 Banc · 16 min par match (12 à 21)<" in f("Banc")          # 10 derniers matchs, « Jr. » ignoré
    assert "🔄 Titulaire une fois sur deux" in f("Demi")
    assert "🔀 Nouvelle équipe : 2 matchs avec DAL (banc, 20 min par match)" in f("Neuf")
    assert f("Inconnu") == "" and fiches.role_html("NFL", _r("Alpha")) == "" and fiches.role_html(None, _r("Alpha")) == ""


def test_equipe_seulement_si_elle_joue_ce_match():
    assert fiches.fiche("NBA", _r("Alpha"))["equipe"] == "DAL"
    assert fiches.fiche("NBA", _r("Alpha", "SAC @ BOS"))["equipe"] == "SAC"
    assert fiches.fiche("NBA", _r("Alpha", "DAL @ SAC")) is None           # deux homonymes : on ne devine pas
    assert fiches.fiche("NBA", _r("Alpha", "NY @ BOS")) is None


def test_logos():
    assert "/nba/500-dark/dal.png" in fiches.logo("NBA", "DAL") and "&amp;h=" in fiches.logo("NBA", "DAL")
    assert "nhl/svg/MTL_dark.svg" in fiches.logo("LNH", "MTL") and "/nfl/" in fiches.logo("NFL", "GB")
    assert fiches.logo("UFC", "DAL") == fiches.logo("NBA", '"><b>') == fiches.logo(None, "DAL") == ""
    assert fiches.match_html("LNH", "TOR @ MTL").count("<img") == 2
    assert fiches.match_html(None, "Jon Jones <x> vs B") == "Jon Jones &lt;x&gt; vs B"
    p = lambda s, sp="NFL", **k: fiches.logo_pari(sp, {"match": "DAL @ GB", "selection": s, **k})
    assert "gb.png" in p("GB -3.5") and p("Plus de 47.5") == "" and p("GB", None) == ""
    assert fiches.sport_de("📊", {"sport": "🏈 NFL"}) == "NFL" and fiches.sport_de("🥊", {}) is None


def test_lecture_ratee_ne_casse_rien(monkeypatch):
    import memoire
    monkeypatch.setattr(memoire, "lire", lambda f: 1 / 0)
    assert fiches.role_html("NBA", _r("Alpha")) == "" and fiches.logo_pari("NBA", _r("Alpha")) == ""
    assert fiches.match_html("NBA", "DAL @ BOS").count("<img") == 2


def test_cartes_completes():
    from streamlit.testing.v1 import AppTest

    def app():
        import pandas as pd, ui
        b = {"match": "DAL @ BOS", "marche": "Prop", "selection": "Alpha · plus de 1.5 passes", "joueur": "Alpha",
             "date": "2026-12-23", "cote": 110, "mise": 10.0, "gain": 0.0, "statut": "Suivi"}
        ui.carte_resultat(pd.Series(b), "🏀")
        ui.carte_resultat(pd.Series({**b, "statut": "Gagné"}), "🏀")
        ui.carte_resultat(pd.Series({**b, "match": "Jones vs Smith", "marche": "Gagnant", "selection": "Jones", "joueur": None}), "🥊")
        ui.carte_pick(pd.Series({"Match": "DAL @ BOS", "Marché": "Prop", "Sélection": b["selection"], "joueur": "Alpha", "p_bot": .5,
                                 "p_marche": .48, "Cote": 110, "Edge": .05, "Cote min.": 105, "Book": "bet365", "Note": ""}),
                      "bet365", "20:00", "🏀")
        ui.afficher_matchs(pd.DataFrame([{"match": "TOR @ MTL", "heure": "19:00", "entete": "", "pari": "Gagnant · MTL",
                                          "cote": "1,9", "chances": "50%", "avantage": "1%", "etat": ""}]), "LNH")
    at = AppTest.from_function(app, default_timeout=30).run()
    assert not at.exception
    m = [x.value for x in at.markdown]
    assert [x.count("<img") for x in m] == [3, 3, 0, 3, 2]
    assert ["⭐ Titulaire" in x for x in m] == [True, False, False, True, False]      # pas de rôle sur un pari réglé
