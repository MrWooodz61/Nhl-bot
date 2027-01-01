"""1er janv. 2027 : app simplifiée et Top 3 du jour. La règle est fixée d'avance : ces tests l'empêchent de changer sans qu'on le voie."""
import os
import pathlib
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import pytest

import simple

TZ = ZoneInfo("America/Toronto")
R = pathlib.Path(__file__).resolve().parent.parent
J = "2027-01-05"


def t(h, m=5, j=5):
    return datetime(2027, 1, j, h, m, tzinfo=TZ)


def bk(*lignes):
    """(match, sélection, chances, cote américaine, méthode, statut)"""
    return pd.DataFrame([{"date": J, "match": a, "marche": "Prop", "selection": s, "p_bot": p, "cote": c, "methode": m, "statut": st}
                         for a, s, p, c, m, st in lignes])


NBA = bk(("A @ B", "n1", .60, -125, "ancienne", "Suivi"), ("A @ B", "n2", .59, -110, "ancienne", "Suivi"), ("C @ D", "n3", .55, 100, "ancienne", "Suivi"),
         ("E @ F", "n4", .70, -140, "ancienne", "Suivi"), ("G @ H", "n5", .49, 130, "ancienne", "Suivi"), ("I @ J", "n6", .65, -105, "pinnacle", "Suivi"),
         ("K @ L", "n7", .66, -105, "pinnacle", "En attente"))
LNH = bk(("M @ N", "h1", .57, -115, "pinnacle", "Suivi"), ("O @ P", "h2", .64, -110, "ancienne", "Suivi"), ("Q @ R", "h3", .53, 105, "", "Suivi"))
B = {"NBA": NBA, "LNH": LNH}
DEB = {(s, m): t(19, 30) for s, d in B.items() for m in d["match"]}
VIDE = pd.DataFrame()


def noms(l):
    return [x["selection"] for x in l if x["rang"]]


def test_la_regle_choisit_les_trois_plus_probables():
    l = simple.choisir(VIDE, B, DEB, t(14), "NBA")
    assert l[0]["rang"] == 0                                   # le repère du premier choix
    # n1 (60 %, 1,80), h1 (57 %), n3 (55 %). Pas n2 (même match), n4 (cote 1,71), n5 (49 %), n6 (pas l'ancienne), n7 (misé), h2 (ancienne au hockey)
    assert noms(l) == ["n1", "h1", "n3"] and [x["rang"] for x in l] == [0, 1, 2, 3]
    assert l[1]["section"] == simple.ANCIENNE and l[2]["section"] == simple.AUTRES


def test_bornes_incluses():
    d = bk(("A @ B", "x", .50, -133.3333, "ancienne", "Suivi"))         # exactement 1,75 et 50 %
    assert noms(simple.choisir(VIDE, {"NBA": d}, {("NBA", "A @ B"): t(19)}, t(14), "NBA")) == ["x"]


def test_rien_avant_14h_ni_par_la_page_lnh_seule():
    assert simple.choisir(VIDE, B, DEB, t(13, 59), "NBA") == []
    assert simple.choisir(VIDE, B, DEB, t(14), "LNH") == []
    assert simple.choisir(VIDE, B, DEB, t(14).replace(year=2026), "NBA") == []      # pas avant le début du test


def test_match_commence_ou_heure_inconnue():
    d = dict(DEB); d[("NBA", "A @ B")] = t(14, 8); d.pop(("LNH", "M @ N"))
    assert noms(simple.choisir(VIDE, B, d, t(14), "NBA")) == ["n3", "h3"]


def test_un_pick_note_ne_change_jamais_et_on_complete():
    un = pd.DataFrame(simple.choisir(VIDE, {"NBA": NBA.iloc[2:3]}, DEB, t(14), "NBA"), columns=simple.COLS)
    assert noms(un.to_dict("records")) == ["n3"]
    suite = simple.choisir(un, B, DEB, t(18, 32), "LNH")       # un passage suivant, même de la page LNH, complète
    assert noms(suite) == ["n1", "h1"] and [x["rang"] for x in suite] == [2, 3]
    plein = pd.concat([un, pd.DataFrame(suite, columns=simple.COLS)], ignore_index=True)
    assert simple.choisir(plein, B, DEB, t(20), "NBA") == []


def test_jour_vide_garde_son_repere():
    l = simple.choisir(VIDE, {"NBA": NBA.iloc[:0], "LNH": LNH.iloc[:0]}, {}, t(14), "NBA")
    assert [x["rang"] for x in l] == [0]
    assert simple.choisir(pd.DataFrame(l, columns=simple.COLS), {"NBA": NBA.iloc[:0]}, {}, t(17), "NBA") == []


def test_resultats_et_fiche():
    top = pd.DataFrame(simple.choisir(VIDE, B, DEB, t(14), "NBA"), columns=simple.COLS)
    n, h = NBA.copy(), LNH.copy()
    n.loc[0, "statut"], n.loc[2, "statut"], h.loc[0, "statut"] = "Suivi · Gagné", "Suivi · Remboursé", "Suivi · Perdu"
    r = simple.avec_resultats(top, {"NBA": n, "LNH": h})
    assert list(r["res"]) == ["Gagné", "Perdu", "Remboursé"]
    g, p, x = simple.fiche(r["res"], r["cote"])
    assert (g, p) == (1, 1) and x == pytest.approx(8 - 10, abs=.01)


def test_bilan_par_section():
    n = bk(("A @ B", "a", .5, 100, "ancienne", "Suivi · Gagné"), ("A @ B", "b", .5, 150, "pinnacle", "Gagné"), ("A @ B", "c", .5, 150, "", "Suivi · Perdu"),
           ("A @ B", "d", .5, 150, "", "Retiré"), ("A @ B", "e", .5, 150, "", "En attente"))
    f = simple.bilan_sections({"NBA": n, "LNH": n.assign(date="2026-12-23")})
    assert f[(simple.ANCIENNE, "NBA")] == (1, 0, 10.0) and f[(simple.BOT, "Tous")] == (1, 0, 15.0) and f[(simple.AUTRES, "Tous")] == (0, 1, -10.0)
    assert (simple.BOT, "LNH") not in f                        # avant le 24 déc. : pas compté


def test_cote_minimale():
    assert simple.cote_minimale(.589, 1.76) == 1.75            # Austin Reaves, 31 déc.
    assert simple.cote_minimale(.5112, 2.01) == 1.96           # Suivi sous 3 % : juste prix


def test_seul_le_robot_note(monkeypatch):
    import parallele
    ecrits = []
    monkeypatch.setattr(parallele, "est_robot", lambda: False)
    assert simple.noter(lambda f: (VIDE, None), lambda *a: ecrits.append(a), None, "", t(14), "NBA") is False and not ecrits
    monkeypatch.setattr(parallele, "est_robot", lambda: True)
    monkeypatch.setattr(simple, "_debuts", lambda *a: DEB)
    lire = lambda f: ({"bankroll_nba.csv": NBA, "bankroll_lnh.csv": LNH}.get(f, VIDE), None)
    assert simple.noter(lire, lambda *a: ecrits.append(a) or True, None, "", t(14), "NBA") is True
    assert [e[0] for e in ecrits] == ["top3.csv"] and len(ecrits[0][1]) == 4       # jamais une bankroll
    monkeypatch.setattr(simple, "_debuts", lambda *a: 1 / 0)                       # une panne ne fait pas planter la page
    assert simple.noter(lire, lambda *a: True, None, "", t(14), "NBA") is False


def test_rien_n_a_disparu_de_l_app():
    """Ce qui est caché dans « Plus » continue de rouler : le robot doit noter exactement la même chose qu'avant."""
    for f, appels in (("app.py", ("bonnes.ajouter(", "ui.noter_analyse(", "compare_props.noter(", "ui.onglet_matchs(", "ui.noter_fermeture(", "journal_ecrire(journal")),
                      ("equipes.py", ("bonnes.ajouter(", "ui.noter_analyse(", "compare_props.noter_observation(", "ui.onglet_matchs(", "ui.noter_fermeture(", "formes.completer("))):
        s = R.joinpath(f).read_text(encoding="utf-8")
        assert all(a in s for a in appels), f
    s = R.joinpath("app.py").read_text(encoding="utf-8")
    assert 'if _sp_url == "UFC":' in s                         # le robot ouvre encore la page UFC
