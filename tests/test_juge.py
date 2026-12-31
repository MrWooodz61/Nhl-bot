"""24 déc. : Pinnacle décide des props NBA (juge.py) et onglet « Bonnes chances » (bonnes.py)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import pytest
import bonnes, equipes, juge, nba_props as nbp, oddspapi, parallele, ui

TZ = ZoneInfo("America/Toronto")
Q = datetime(2026, 12, 26, 14, 1, tzinfo=TZ)
M = {"dom": "DEN", "vis": "LAL", "nom_dom": "Denver Nuggets", "nom_vis": "Los Angeles Lakers", "debut": Q.replace(hour=20), "date_espn": "20261226"}
AV = pd.DataFrame([M])
CONNUS = {nbp.norm(x): x for x in ("Nikola Jokic", "LeBron James", "Tim Hardaway Jr.", "Nicolas Claxton")}


def _lst(*lignes, lu=Q, periode="result"):
    return [{"noms": ("Denver Nuggets", "Los Angeles Lakers"), "prix": {}, "jour": "2026-12-26", "lu_le": lu.isoformat(), "lignes": [
        {"type": t, "periode": periode, "ligne": l, "prop": True, "issue": i, "joueur": j, "prix": p} for j, t, l, i, p in lignes]}]


def _deux(j, stat, l, a, b):
    return (j, f"playertotals-{stat}", l, "Over", a), (j, f"playertotals-{stat}", l, "Under", b)


def test_noms_et_heures():
    f = juge.nom_commun(CONNUS, nbp.norm)
    assert f("Jokic, Nikola") == f("Nikola Jokić") == "nikolajokic" and f("Hardaway Jr., Tim") == f("Tim Hardaway") == nbp.norm("Tim Hardaway Jr.")
    assert f("Claxton, Nic") == "nicolasclaxton" and f("Inconnu, Paul") == "paulinconnu"
    g = juge.nom_commun({"jalenwilliams": "Jalen Williams", "jaylinwilliams": "Jaylin Williams"}, nbp.norm)
    assert g("Williams, J.") not in ("jalenwilliams", "jaylinwilliams")                 # deux possibilités : on ne devine pas
    b, p = _lst(), _lst(lu=Q + timedelta(minutes=2))
    assert juge.lues_ensemble(b, p, Q + timedelta(minutes=5))
    assert not juge.lues_ensemble(b, p, Q + timedelta(minutes=40))                         # bet365 trop vieux
    assert not juge.lues_ensemble(_lst(lu=Q.replace(hour=18, minute=30)), p, Q.replace(hour=18, minute=31))   # Pinnacle de 14 h
    assert not juge.lues_ensemble(b, [], Q) and not juge.lues_ensemble([], p, Q)
    assert juge.a_temps(M["debut"], Q) and not juge.a_temps(Q + timedelta(minutes=59), Q) and not juge.a_temps(Q.replace(hour=23), Q.replace(hour=18))


def test_prix_douteux_et_quart_ignores():
    f = juge.nom_commun(CONNUS, nbp.norm); J = "Jokic, Nikola"
    n = lambda i, p: (J, "players-points", 0, i, p)
    px = juge.prix(_lst(n("5+", 1.49), n("10+", 1.02), n("20+", 1.4), *_deux(J, "points", 25.5, 1.9, 1.9)), M, f)
    assert ("player_points", "nikolajokic", 4.5, True) not in px                          # 5+ à 1,49 quand 10+ paie 1,02 : prix d'un quart
    assert px[("player_points", "nikolajokic", 19.5, True)] == 1.4 and px[("player_points", "nikolajokic", 25.5, False)] == 1.9
    assert juge.prix(_lst(n("20+", 1.4), periode="p1"), M, f) == {}
    assert juge.prix(_lst(n("20+", 1.4), (J, "playertotals-points", 19.5, "Over", 1.6)), M, f) == {}     # deux prix pour le même pari
    assert juge.chances(_lst((J, "playertotals-points", 25.5, "Over", 1.9)), AV, f) == {}     # un seul côté chez Pinnacle


def test_loi_et_moyenne():
    assert juge.plus_de(0.5, 2.0, 28.26) == pytest.approx(1 - (28.26 / 30.26) ** 28.26, abs=1e-9)
    for k in juge.DISPERSION.values():
        for l, p in ((22.5, 0.5), (4.5, 0.43), (1.5, 0.61)):
            assert juge.plus_de(l, juge.moyenne_de(l, p, k), k) == pytest.approx(p, abs=1e-6)
            assert juge.plus_de(l - 1, juge.moyenne_de(l, p, k), k) > p


def test_les_deux_listes():
    J, L = "Jokic, Nikola", "James, LeBron"
    pin = _lst(*_deux(J, "points", 25.5, 1.87, 1.95), *_deux(L, "assists", 7.5, 2.05, 1.8))
    b365 = _lst(*_deux(J, "points", 25.5, 2.02, 1.77), (J, "players-points", 0, "20+", 1.44), (J, "players-points", 0, "15+", 1.05),
                *_deux(L, "assists", 7.5, 2.0, 1.75))
    c = bonnes.candidats(b365, pin, AV, CONNUS, set(), nbp, Q)
    assert [(r["liste"], r["selection"]) for r in c] == [("chances", "Nikola Jokic · plus de 19.5 points"), ("prix", "Nikola Jokic · plus de 25.5 points")]
    assert c[0]["chances"] >= bonnes.CHANCES_MIN and all(0 <= r["edge_pin"] <= bonnes.AVANTAGE_MAX and r["statut"] == "En attente" for r in c)
    assert bonnes.candidats(b365, pin, AV, CONNUS, {"nikolajokic"}, nbp, Q) == []                        # absent
    assert bonnes.candidats(b365, pin, AV.assign(debut=Q + timedelta(minutes=30)), CONNUS, set(), nbp, Q) == []
    df, ch = bonnes.ajouter(pd.DataFrame(), c)
    df2, ch2 = bonnes.ajouter(df, [dict(c[0], selection="autre", cote=999)])
    assert ch and not ch2 and len(df2) == 2                                                              # jamais remplacé
    sais = pd.DataFrame([{**M, "id": "7"}])
    box = [{"joueur": "Nikola Jokic", "PTS": 22, "REB": 9, "AST": 8, "3PT": 1}]
    r, ch = bonnes.regler(df, sais, lambda i: box, lambda x, b: equipes.regler_prop(x, b, nbp))
    assert ch and dict(zip(r["liste"], r["statut"])) == {"chances": "Gagné", "prix": "Perdu"} and set(df["statut"]) == {"En attente"}
    assert [x["Passés"] for x in bonnes.bilan(r)] == ["1 sur 1 (100%)", "0 sur 1 (0%)"]
    assert bonnes.regler(r, sais, lambda i: 1 / 0, None)[1] is False                                     # déjà réglé : on n'y touche plus
    assert set(bonnes.regler(df, sais, lambda i: [], lambda x, b: equipes.regler_prop(x, b, nbp))[0]["statut"]) == {"En attente"}


def _cand(**k):
    return {"Match": "LAL @ DEN", "Sélection": "X", "joueur": "X", "Cote": 110, "Edge": 0.05, "p_bot": 0.5, "p_ancien": 0.5,
            "_edge_ancien": 0.05, "_ancienne_bon": True, "juge": "", **k}


def test_ancienne_methode_en_suivi(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: None)
    c = pd.DataFrame([_cand(), _cand(**{"Sélection": "Y", "joueur": "Y", "juge": "pinnacle", "p_bot": 0.4, "Edge": -0.16}),
                      _cand(**{"Sélection": "Z", "joueur": "Z", "juge": "pinnacle"}), _cand(**{"Sélection": "W", "joueur": "W", "_ancienne_bon": False})])
    a = equipes.anciens_picks(c, c[c["Sélection"] == "Z"])
    assert set(a["Sélection"]) == {"X", "Y"} and set(a["p_bot"]) == {0.5} and set(a["juge"]) == {"ancienne"}
    assert equipes.anciens_picks(c.drop(columns="_ancienne_bon"), c).empty and equipes.anciens_picks(pd.DataFrame(), None).empty
    assert [ui.champs_suivi(r).get("methode") for _, r in c.iterrows()] == [None, "les deux", "les deux", None]
    assert ui.champs_suivi(a.iloc[0])["methode"] == "ancienne"
    vide = pd.DataFrame(columns=["date", "match", "selection", "statut", "note", "ajoute_le", "modele"])
    l = [{"date": "2026-12-26", "match": "LAL @ DEN", "selection": s, "cote": 110, "mise": 15.0, "statut": "En attente"} for s in "XY"]
    bk, ch = ui.ajouter_suivis(vide, [], lambda r: True, anciennes=l)
    assert ch and set(bk["statut"]) == {"Suivi"} and set(bk["note"]) == {ui.NOTE_ANCIENNE}
    assert ui.depuis_v2(bk).pipe(ui.sans_suivis).empty                                                   # jamais dans la bankroll


def test_lecture_pinnacle_jusqu_a_la_limite(monkeypatch):
    lus = []
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(oddspapi, "_recaler", lambda c: None)
    monkeypatch.setattr(oddspapi, "utilisees_ce_mois", lambda: 220)
    monkeypatch.setattr(oddspapi, "_gagnants", lambda c, sp, p, site: lus.append((sp, site)) or [{"x": 1}])
    monkeypatch.setattr(oddspapi, "_ECHECS", {})

    class D(datetime):
        @classmethod
        def now(cls, tz=None):
            return Q
    monkeypatch.setattr(oddspapi, "_dt", D)
    for sp in ("NBA", "LNH", "NFL"):
        oddspapi.gagnants("k", sp, "pinnacle")
    assert lus == [("NBA", "pinnacle"), ("LNH", "pinnacle"), ("NFL", "pinnacle")]      # il décide dans les trois sports
    monkeypatch.setattr(oddspapi, "utilisees_ce_mois", lambda: 245)
    monkeypatch.setattr(oddspapi, "reserve", lambda: 5)
    assert oddspapi.gagnants("k", "NBA", "pinnacle") == [] and len(lus) == 3


def test_affichage():
    from streamlit.testing.v1 import AppTest

    def app():
        import pandas as pd, bonnes, ui
        r = {"liste": "chances", "date": "2026-12-26", "debut": "2026-12-26T20:00:00-05:00", "match": "LAL @ DEN", "marche": "Prop", "mise": 10.0,
             "selection": "Nikola Jokic · plus de 19.5 points", "cote": -250, "statut": "En attente", "gain": 0.0, "joueur": "Nikola Jokic", "chances": .75, "edge_pin": .05}
        bonnes.page(pd.DataFrame([r, {**r, "liste": "prix", "statut": "Gagné", "gain": 4.0}] + [{**r, "date": "2026-12-25", "statut": "Perdu", "gain": -10.0}] * 9), "2026-12-26")
        bonnes.page(pd.DataFrame(), "2026-12-26")
        ui.page_suivis(pd.DataFrame([{**r, "statut": s, "note": ui.NOTE_ANCIENNE} for s in ("Suivi", "Suivi · Perdu")]), "🏀")
    at = AppTest.from_function(app, default_timeout=30).run()
    assert not at.exception
    t = " ".join(m.value for m in at.markdown)
    assert "🎯 Bonnes chances (1)" in t and "💰 Meilleur prix (1)" in t and "1,33 et +" in t and "🕰️ Ancienne méthode (1)" in t


def _p(i, mise=20.0, match="A @ B", **k):
    return {"date": "2026-12-26", "match": match, "selection": f"Joueur {chr(97 + i)} · plus de 1.5 passes", "mise": mise, "statut": "En attente", "gain": 0.0,
            "modele": ui.MODELE, **k}


def test_props_pinnacle_sans_plafond():
    vide = pd.DataFrame(columns=["date", "match", "selection", "statut", "mise", "gain", "modele"])
    l = [_p(i, methode="pinnacle") for i in range(10)]
    garde, hors = ui.limiter_mises(vide, l + [_p(0, methode="les deux")] + [_p(20 + i, match=f"M{i} @ N") for i in range(4)])
    assert [d["mise"] for d in garde[:10]] == [20.0] * 10                              # 200 $ sur un seul match : gardé
    assert sum(d["mise"] for d in garde if "methode" not in d) == 50.0                  # les autres paris gardent leur 5 %
    assert [d["selection"] for d in hors if d.get("methode")] == ["Joueur a · plus de 1.5 passes"]     # une seule prop par joueur
    bk = pd.DataFrame(garde)                                                            # passage suivant : tout ça est déjà pris
    g2, h2 = ui.limiter_mises(bk, [_p(i, methode="pinnacle", match="C @ D") for i in range(10, 25)] + [_p(1, methode="pinnacle")])
    assert len(g2) == 10 and len(h2) == 6                                               # frein de sécurité à 400 $ par jour


def test_mise_fixe_pour_pinnacle_seulement():
    r = {"p_bot": 0.70, "Cote": -180, "juge": "pinnacle"}
    assert ui.unites(0.67, -180) > 1.0 and ui.unites_de({**r, "p_bot": 0.67}) == 1.0     # Kelly miserait plus : quand même 1 u
    assert ui.unites_de({**r, "p_bot": 0.51}) == 1.0
    for j in ("ancienne", "", None, float("nan")):
        assert ui.unites_de({**r, "juge": j}) == ui.unites(0.70, -180)                    # ancienne méthode, matchs, autres sports : inchangé
    assert ui.unites_de({"p_bot": 0.52, "Cote": 110}) == ui.unites(0.52, 110)
    assert ui.unites_de(pd.Series({**r, "juge": "pinnacle"})) == 1.0
