"""24 déc. : Pinnacle décide aussi des props NFL, et onglet « Bonnes chances » en NFL et en LNH (suivi seulement)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo
import pandas as pd
import pytest
import bonnes, equipes, juge, memoire, nfl_props, nhl_props, oddspapi, robot

TZ = ZoneInfo("America/Toronto")
D = datetime(2026, 12, 27, 13, 0, tzinfo=TZ)                    # dimanche 13 h
Q = D - timedelta(minutes=68)
M = {"dom": "NYJ", "vis": "NE", "nom_dom": "New York Jets", "nom_vis": "New England Patriots", "debut": D, "date_espn": "20261227"}
C = {nfl_props.norm(x): x for x in ("Garrett Wilson", "Drake Maye")}


def _lst(*l, lu=Q, noms=("New York Jets", "New England Patriots"), jour="2026-12-27"):
    return [{"noms": noms, "prix": {}, "jour": jour, "lu_le": lu.isoformat(), "lignes": [
        {"type": t, "periode": "result", "ligne": x, "prop": True, "issue": i, "joueur": j, "prix": p} for j, t, x, i, p in l]}]


def _deux(j, stat, x, a, b):
    return (j, f"playertotals-{stat}", x, "Over", a), (j, f"playertotals-{stat}", x, "Under", b)


def test_marge_puissance():
    for a, b in ((1.9, 1.9), (3.4, 1.33), (6.0, 1.12)):
        p, q = juge.sans_marge(a, b, "LNH"), juge.sans_marge(b, a, "LNH")
        assert p + q == pytest.approx(1, abs=1e-6)
    assert juge.sans_marge(1.9, 1.9, "NFL") == pytest.approx(0.5)
    assert juge.sans_marge(3.4, 1.33, "LNH") < juge.sans_marge(3.4, 1.33)              # le côté rare est moins gonflé
    assert juge.sans_marge(3.4, 1.33) == pytest.approx((1 / 3.4) / (1 / 3.4 + 1 / 1.33))    # NBA : méthode de l'étude, inchangée


def test_bon_moment():
    f = lambda debut, q, sp: juge.a_temps(debut, q, sp)
    assert f(D, Q, "NFL") and not f(D, D - timedelta(minutes=59), "NFL")
    assert not f(D, D - timedelta(days=1), "NFL") and not f(D.replace(hour=20), D.replace(hour=11, minute=45), "NFL")     # la veille, le matin
    assert f(D.replace(hour=20, minute=20), D.replace(hour=14, minute=2), "NFL") and f(D.replace(hour=22), D.replace(hour=14), "NBA")
    assert not f(D.replace(hour=20), D.replace(hour=18, minute=1), "NFL")


def test_nfl_prix_et_touches():
    canon = juge.nom_commun(C, nfl_props.norm)
    b = _lst(("Wilson, Garrett", "players-td", 0, "Yes", 2.9), ("Wilson, Garrett", "players-td", 0, "2+", 14.0),
             ("Wilson, Garrett", "players-receptions", 0, "5+", 1.7), ("Wilson, Garrett", "players-td", 0, "peut-être", 9.0))
    assert juge.prix(b, M, canon, "NFL") == {("player_anytime_td", "garrettwilson", 0.5, True): 2.9, ("player_anytime_td", "garrettwilson", 1.5, True): 14.0,
                                             ("player_receptions", "garrettwilson", 4.5, True): 1.7}
    assert juge.prix(b, M, canon) == {}                                                  # les stats NBA ne se mélangent pas


def test_verges():
    assert juge.verges("player_reception_yds", 60.5, 60.5, 0.53) == pytest.approx(0.53, abs=1e-6)
    p = [juge.verges("player_reception_yds", x, 60.5, 0.53) for x in (29.5, 39.5, 49.5, 60.5, 79.5)]
    assert p == sorted(p, reverse=True) and p[0] > 0.8 and juge.verges("player_reception_yds", 1.5, 60.5, 0.5) is None
    assert juge.verges("player_pass_yds", 20.5, 25.5, 0.5) is None
    for m, (petit, gros) in juge._VERGES.items():
        assert all(list(t) == sorted(t, reverse=True) for t in (petit, gros) if t)


def test_listes_nfl():
    pin = _lst(*_deux("Wilson, Garrett", "receptions", 5.5, 1.9, 1.9), *_deux("Maye, Drake", "passyards", 240.5, 1.87, 1.95))
    b = _lst(*_deux("Wilson, Garrett", "receptions", 5.5, 2.1, 1.7), ("Wilson, Garrett", "players-receptions", 0, "4+", 1.33),
             *_deux("Maye, Drake", "passyards", 240.5, 1.8, 1.9))
    av = pd.DataFrame([M])
    r = bonnes.candidats(b, pin, av, C, set(), nfl_props, Q, "NFL")
    assert [(x["liste"], x["selection"]) for x in r] == [("chances", "Garrett Wilson · plus de 3.5 attrapés"), ("prix", "Garrett Wilson · plus de 5.5 attrapés")]
    assert bonnes.candidats(b, pin, av, C, set(), nfl_props, D - timedelta(hours=9), "NFL") == []
    df = pd.DataFrame(r)
    box = [{"joueur": "Garrett Wilson", "PASS_YDS": None, "RUSH_YDS": 0.0, "REC_YDS": 40.0, "REC": 5.0, "TD": 0.0}]
    f, ch = bonnes.regler(df, pd.DataFrame([{**M, "id": "9"}]), lambda i: box, lambda x, bx: equipes.regler_prop(x, bx, nfl_props))
    assert ch and dict(zip(f["liste"], f["statut"])) == {"chances": "Gagné", "prix": "Perdu"}


def test_props_que_propline_n_a_pas():
    pin, b = _lst(*_deux("Wilson, Garrett", "receptions", 5.5, 1.9, 1.9)), _lst(*_deux("Wilson, Garrett", "receptions", 5.5, 2.1, 1.7))
    canon, av = juge.nom_commun(C, nfl_props.norm), pd.DataFrame([M])
    sj = pd.DataFrame([{"cle": "garrettwilson", "joueur": "Garrett Wilson", "equipe": "NYJ", "ordre": i, "REC": 6.0} for i in range(6)])
    r = equipes.props_pinnacle_seul(b, av, juge.chances(pin, av, canon, "NFL"), set(), sj, set(), nfl_props, canon, C, {}, {}, "NFL")
    assert [(x["Sélection"], x["Cote"], x["juge"]) for x in r] == [("Garrett Wilson · plus de 5.5 attrapés", 110, "pinnacle"), ("Garrett Wilson · moins de 5.5 attrapés", -143, "pinnacle")]


N = ("Montréal Canadiens", "Toronto Maple Leafs")


def _box(*pl):
    return {"playerByGameStats": {"homeTeam": {"forwards": [dict(zip(("goals", "assists", "sog", "toi"), v), name={"default": n}) for n, *v in pl]}, "awayTeam": {}}}


def test_listes_lnh_et_reglement():
    q = datetime(2026, 12, 26, 14, 2, tzinfo=TZ)
    reps = [NS(away=NS(abbrev="TOR", name=N[1]), home=NS(abbrev="MTL", name=N[0]), start_local="19:00"), NS(away=None, home=None, start_local="?")]
    av = bonnes.matchs_lnh(reps, "2026-12-26", TZ)
    assert len(av) == 1 and av["debut"].iloc[0] == q.replace(hour=19, minute=0)
    k = dict(lu=q, noms=N, jour="2026-12-26")
    pin = _lst(*_deux("Suzuki, Nick", "assists", 0.5, 2.4, 1.6), *_deux("Matthews, Auston", "goals", 0.5, 2.3, 1.63),
               *_deux("Pettersson, Elias", "points", 0.5, 1.9, 1.9), *_deux("Matthews, Auston", "shotsongoal", 3.5, 1.9, 1.9), **k)
    b = _lst(("Suzuki, Nick", "players-assists", 0, "1+", 2.6), ("Matthews, Auston", "players-anytimegoalscorer", 0, "Yes", 2.2),
             ("Pettersson, Elias", "players-points", 0, "1+", 2.1), ("Matthews, Auston", "players-shotsongoal", 0, "2+", 1.12), **k)
    connus = bonnes.noms_lnh(pin, nhl_props.norm)
    assert connus == {"nicksuzuki": "Nick Suzuki", "austonmatthews": "Auston Matthews"}               # deux Elias Pettersson : on passe
    r = bonnes.candidats(b, pin, av, connus, set(), nhl_props, q, "LNH")
    assert [(x["liste"], x["marche"], x["selection"], x["cote"]) for x in r] == [("prix", "assists", "Nick Suzuki plus de 0.5 passes", 160)]
    assert bonnes._texte("LNH", r[0]) == "Nick Suzuki · 1 passe ou plus"
    df = pd.DataFrame(r)
    regle = lambda box, jeux={"TOR @ MTL": 7}: bonnes.regler_lnh(df, lambda j: jeux, lambda g: box)[0]["statut"].iloc[0]
    assert regle(_box(("N. Suzuki", 0, 1, 2, "19:05"))) == "Gagné" and regle(_box(("N. Suzuki", 2, 0, 2, "19:05"))) == "Perdu"
    assert regle(_box(("N. Suzuki", 0, 0, 0, "00:00"))) == "Remboursé" == regle(_box(("C. Caufield", 0, 1, 1, "18:00")))
    assert regle({}) == "En attente" == regle(_box(), {})                                             # feuille ou match pas prêts
    g = bonnes.regler_lnh(df, lambda j: {"TOR @ MTL": 7}, lambda g: _box(("N. Suzuki", 0, 1, 2, "19:05")))[0]
    assert g["gain"].iloc[0] == 16.0 and df["statut"].iloc[0] == "En attente"


def test_lecture_nfl():
    f, H = oddspapi.lecture_du_matin, lambda h, m, j=27: datetime(2026, 12, j, h, m, tzinfo=TZ)
    assert f(H(11, 42), H(13, 0), "NFL") and f(H(12, 25), H(13, 0), "NFL")                       # la même lecture sert jusqu'au match
    assert not f(H(11, 2), H(13, 0), "NFL") and not f(H(14, 1), H(16, 5), "NFL") and not f(H(12, 0, 26), H(13, 0), "NFL")
    assert f(H(11, 42), H(13, 0)) and f(H(10, 41), H(12, 0)) and not f(H(14, 1), H(15, 0))         # NBA et LNH : 25 déc.


def test_robot_nfl(monkeypatch):
    monkeypatch.setattr(robot, "SPORTS", ["NBA", "NFL"])
    monkeypatch.delenv("FORCER", raising=False)
    matchs = {"NFL": [datetime(2026, 12, 27, 18, 0, tzinfo=timezone.utc), datetime(2026, 12, 27, 21, 5, tzinfo=timezone.utc)],
              "NBA": [datetime(2026, 12, 27, 18, 0, tzinfo=timezone.utc)]}
    monkeypatch.setattr(robot, "debuts", lambda sp, m: matchs[sp])
    a = lambda h, m: robot.a_ouvrir(datetime(2026, 12, 27, h, m, tzinfo=TZ).astimezone(timezone.utc))
    assert a(11, 40) == ["NBA", "NFL"] == a(11, 51) and a(11, 30) == [] == a(12, 5) and a(12, 30) == ["NBA", "NFL"]
    assert a(15, 0) == [] and a(15, 40) == ["NFL"]                                                 # 16 h 05 : déjà misé à 14 h


def test_matchs_notes(monkeypatch):
    f = pd.DataFrame([["NFL", "id1", "Jets", "Patriots", "2026-12-27T18:00:00.000Z"], ["NBA", "id2", "a", "b", "2026-12-27T18:00:00.000Z"]],
                     columns=["sport", "fixture", "dom", "vis", "debut"])
    monkeypatch.setattr(memoire, "lire", lambda n: (f, "sha"))
    ev = lambda i, h="2026-12-27T18:00:00Z": {"fixtureId": i, "startTime": h}
    assert oddspapi._matchs_notes("NFL", [ev("id1")])["id1"][1:] == ("Jets", "Patriots", "2026-12-27T18:00:00.000Z")
    assert oddspapi._matchs_notes("NFL", [ev("id1"), ev("id2")]) is None and oddspapi._matchs_notes("NFL", []) is None      # inconnu : on redemande
    assert oddspapi._matchs_notes("NFL", [ev("id1", "2026-12-28T01:00:00Z")]) is None                                      # match déplacé
    assert oddspapi._matchs_notes("NFL", [{"fixtureId": "id1"}]) is None                                                  # pas d'heure reçue
    monkeypatch.setattr(memoire, "lire", lambda n: 1 / 0)
    assert oddspapi._matchs_notes("NFL", [ev("id1")]) is None


def test_lnh_misee_avec_plafonds(monkeypatch):
    import cloture, ui
    q = datetime(2026, 12, 26, 14, 2, tzinfo=TZ)
    av = pd.DataFrame([{"vis": "TOR", "dom": "MTL", "nom_vis": N[1], "nom_dom": N[0], "debut": q.replace(hour=19), "date_espn": "x"}])
    k = dict(lu=q, noms=N, jour="2026-12-26")
    pin = _lst(*_deux("Suzuki, Nick", "assists", 0.5, 2.4, 1.6), *_deux("Suzuki, Nick", "points", 0.5, 1.6, 2.4), **k)
    b = _lst(("Suzuki, Nick", "players-assists", 0, "1+", 2.7), ("Suzuki, Nick", "players-points", 0, "1+", 1.7), **k)
    connus = bonnes.noms_lnh(pin, nhl_props.norm)
    f = lambda b_, abs_=frozenset(), m=q: juge.props_lnh(b_, pin, av, connus, abs_, nhl_props.norm, {"TOR @ MTL": "19:00"}, m)
    r = f(b)
    assert [(x["Marché"], x["Sélection"], x["juge"]) for x in r] == [("assists", "Nick Suzuki plus de 0.5 passes", "pinnacle"), ("points", "Nick Suzuki plus de 0.5", "pinnacle")]
    assert r[0]["p_bot"] == r[0]["p_marche"] == pytest.approx(juge.sans_marge(2.4, 1.6, "LNH")) and 0.03 < r[0]["Edge"] < 0.12
    assert f(b, {"nicksuzuki"}) == [] == f([]) and f(b, m=q.replace(hour=18, minute=20)) == []
    p = lambda i: {"date": "2026-12-26", "match": f"A{i} @ B{i}", "selection": f"Joueur{'abcdefghij'[i]} plus de 0.5", "mise": 10.0, "methode": "pinnacle"}
    vide = pd.DataFrame(columns=["date", "match", "selection", "mise", "statut", "gain", "methode", "modele"])
    garde, hors = ui.limiter_mises(vide, [p(i) for i in range(8)], "bankroll_lnh.csv")
    assert (len(garde), len(hors)) == (5, 3) and len(ui.limiter_mises(vide, [p(i) for i in range(8)], "bankroll_nfl.csv")[0]) == 8      # 5 % par jour en LNH
    for m, s in (("goals", "Nick Suzuki plus de 0.5 buts"), ("assists", "Nick Suzuki plus de 0.5 passes"), ("points", "Nick Suzuki plus de 0.5")):
        assert ui.texte_pari(m, s) != s and all(ui.explication(m, s)) and ui.joueur_de(s) == "nicksuzuki"
    assert cloture.sans_marge(1 / 2.4, 1 / 1.6, "LNH") == pytest.approx(juge.sans_marge(2.4, 1.6, "LNH"))
    assert cloture.sans_marge(0.5, 0.55, "NBA") == pytest.approx(0.5 / 1.05)
