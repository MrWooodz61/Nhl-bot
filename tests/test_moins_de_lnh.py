"""22 déc. (3.4) : props LNH « moins de »."""
import ast
import pathlib

import pandas as pd

import compare_props as cp
import oddspapi
import ui


def _regler():
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath("app.py").read_text(encoding="utf-8")
    ns = {"nom_court": lambda n: f"{n.split()[0][0]}. {n.split()[-1]}".lower(),
          "cote_en_decimal": lambda c: 1 + c / 100 if c > 0 else 1 + 100 / -c}
    for n in ast.parse(src).body:
        if isinstance(n, ast.FunctionDef) and n.name in ("regler", "stats_joueur"):
            exec(compile(ast.Module([n], []), "app", "exec"), ns)
    return ns["regler"]


G = {"homeTeam": {"abbrev": "MTL", "score": 3}, "awayTeam": {"abbrev": "TOR", "score": 2}}


def _box(groupe="forwards", **kw):
    return {"playerByGameStats": {"homeTeam": {groupe: [{"name": {"default": "N. Suzuki"}, "toi": "18:00", **kw}]}}}


def _pari(sel, marche, point):
    return {"selection": sel, "marche": marche, "point": point, "joueur": "Nick Suzuki", "cote": 100, "mise": 10}


def test_reglement_des_deux_cotes():
    r = _regler()
    moins, plus = (_pari(f"Nick Suzuki {s} de 2.5", "shots_on_goal", 2.5) for s in ("moins", "plus"))
    assert r(moins, G, _box(sog=2)) == ("Gagné", 10.0) and r(plus, G, _box(sog=2)) == ("Perdu", -10.0)
    assert r(moins, G, _box(sog=3)) == ("Perdu", -10.0) and r(plus, G, _box(sog=3)) == ("Gagné", 10.0)
    p = _pari("Nick Suzuki moins de 0.5", "points_1plus", 0.5)
    assert r(p, G, _box(goals=0, assists=0, points=0))[0] == "Gagné"
    assert r(p, G, _box(goals=0, assists=1, points=1))[0] == "Perdu"
    a = _pari("Nick Suzuki moins de 25.5", "goalie_saves", 25.5)
    assert r(a, G, _box("goalies", shotsAgainst=28, goalsAgainst=3))[0] == "Gagné"


def test_joueur_absent_ou_jamais_sur_la_glace_rembourse():
    r = _regler()
    p = _pari("Nick Suzuki moins de 2.5", "shots_on_goal", 2.5)
    assert r(p, G, {}) == ("Annulé", 0.0)
    assert r(p, G, {**_box(sog=0, toi="00:00")}) == ("Annulé", 0.0)


def test_textes():
    t = ui.texte_pari
    assert t("shots_on_goal", "Bobby McMann moins de 2.5") == "Bobby McMann · 2 tirs au but ou moins (moins de 2.5)"
    assert t("shots_on_goal", "Bobby McMann moins de 1.5") == "Bobby McMann · 1 tir au but ou moins (moins de 1.5)"
    assert t("points_1plus", "Bryan Rust moins de 0.5") == "Bryan Rust · aucun point (ni but ni passe) (moins de 0.5)"
    assert t("goalie_saves", "A B moins de 25.5") == "A B · 25 arrêts ou moins (moins de 25.5)"


def test_deux_cotes_et_tableau():
    sites = [{"book": "A", "over": 110, "under": -140}, {"book": "B", "over": 105, "under": -130},
             {"book": "C", "over": 120, "under": None}, {"book": "PrizePicks", "over": -119, "under": -119}]
    d = cp.deux_cotes(sites)
    assert [s["book"] for s in d] == ["A", "B"] and cp.meilleur_moins(d) == {"under": -130, "book": "B"}
    base = {"type": "prop", "Match": "X @ Y", "joueur": "J", "Marché": "shots_on_goal", "point": 2.5, "site_ref": "A",
            "sites": sites, "p_un_site": .45, "p_hist": .4}
    t = cp.tableau(pd.DataFrame([{**base, "Sélection": "J plus de 2.5", "Cote": 110, "Book": "bet365"},
                                 {**base, "Sélection": "J moins de 2.5", "Cote": -135, "Book": "bet365"}]), "2026-12-22")
    assert len(t) == 1 and t.cote[0] == 110 and t.cote_moins[0] == -135 and t.site_moins[0] == "bet365"


def test_cote_bet365_du_bon_cote():
    l = lambda issue, prix: {"type": "playertotals-shots", "prop": True, "joueur": "Suzuki, Nick", "ligne": 2.5,
                             "issue": issue, "prix": prix}
    lst = [{"noms": ("Montreal Canadiens", "Toronto Maple Leafs"), "lignes": [l("Over", 2.0), l("Under", 1.8)], "jour": ""}]
    f = lambda plus: oddspapi.cote_prop(lst, "Montreal Canadiens", "Toronto Maple Leafs", "Nick Suzuki", "shots_on_goal", plus, 2.5)
    assert f(True) == 100 and f(False) == -125
    un_cote = [{**lst[0], "lignes": [{**l("3+", 2.0), "type": "players-shots"}]}]      # « 3+ » : pas de « moins de »
    assert oddspapi.cote_prop(un_cote, "Montreal Canadiens", "Toronto Maple Leafs", "Nick Suzuki", "shots_on_goal", False, 2.5) is None
