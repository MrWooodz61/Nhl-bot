"""Tests de l'audit final : clé avec date, doublon suivi/pari, poids, sigma NFL, bornes du mélange."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui, equipes, parallele


def _robot(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: False)
    monkeypatch.setattr(ui, "notifier", lambda *a, **k: None)


def _pari(date, statut="Gagné", sel="LAL"):
    return {"date": date, "match": "LAL @ DEN", "type": "equipe", "marche": "Vainqueur", "selection": sel,
            "point": None, "joueur": "", "cote": 150, "mise": 10.0, "statut": statut, "gain": 0.0, "modele": ui.MODELE}


def test_match_revanche_pas_bloque_par_ancien_pari(monkeypatch):
    _robot(monkeypatch)
    bk = pd.DataFrame([_pari("2026-11-02")])                       # déjà réglé il y a 7 semaines
    nouveau = dict(_pari("2026-12-21", "En attente"))
    bk2, change = ui.remplacer_picks(bk, [nouveau], lambda r: True)
    assert change and len(bk2) == 2


def test_meme_jour_toujours_pas_de_doublon(monkeypatch):
    _robot(monkeypatch)
    bk = pd.DataFrame([_pari("2026-12-21", "En attente")])
    bk2, change = ui.remplacer_picks(bk, [dict(_pari("2026-12-21", "En attente"))], lambda r: True)
    assert len(bk2) == 1


def test_suivi_revanche_autre_date_accepte(monkeypatch):
    _robot(monkeypatch)
    bk = pd.DataFrame([_pari("2026-11-02", "Suivi · Perdu")])
    bk2, change = ui.ajouter_suivis(bk, [dict(_pari("2026-12-21", "En attente"))], lambda r: True)
    assert change and len(bk2) == 2


def test_suivi_devenu_pari_compte_une_fois():
    t = pd.DataFrame([dict(_pari("2026-12-20", "Suivi · Gagné"), p_bot=0.6),
                      dict(_pari("2026-12-20", "Gagné"), p_bot=0.6),
                      dict(_pari("2026-12-20", "Suivi · Perdu", sel="DEN"), p_bot=0.4)])
    s = ui.sans_doublon_suivi(t)
    assert len(s) == 2 and (s["statut"] == "Gagné").sum() == 1
    assert len(t) == 3                                                # le fichier lui-même n'est pas touché


def test_bonus_poids_retire():
    assert ui.BONUS_POIDS_EQUIPE == 0.0


def test_sigma_nfl_plancher():
    # 3 matchs seulement : l'écart-type intra-échantillon serait minuscule -> plancher 13,5
    s = pd.DataFrame({"dom": ["A", "B", "C"], "vis": ["B", "C", "A"], "neutre": [False] * 3,
                      "pd": [24, 20, 17], "pv": [20, 17, 24]})
    _, _, sigma, *_ = equipes.construire_modele(s, "NFL")
    assert sigma >= 13.8


def test_melange_cote_extreme_ne_plante_pas():
    import ast, math
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")).read()
    fns = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in ("logit", "melanger")]
    ns = {"log": math.log, "exp": math.exp}
    exec(compile(ast.Module(fns, []), "app.py", "exec"), ns)      # app.py lance l'app à l'import : on prend la fonction seule
    app = type("A", (), {"melanger": staticmethod(ns["melanger"])})
    for pm in (0.0, 1.0, 1e-9):
        p = app.melanger(pm, 0.5, 0.25)
        assert 0 < p < 1
    assert 0 < equipes.melanger(1.0, 0.5, 0.25) < 1


def test_melange_borne_20_points():
    p = equipes.melanger(0.5, 0.99, 1.0)            # modèle seul, mais bridé à marché + 20 pts
    assert abs(p - 0.70) < 1e-9


def test_kelly_bornes():
    assert ui.unites(0.5, 100) == ui.UNITE_MIN       # edge 0 -> minimum (le filtre d'edge rejette avant)
    assert ui.unites(0.7, 100) == ui.UNITE_MIN       # edge 40 % > 12 % : suspect -> minimum
    assert ui.unites(0.53, 100) <= ui.UNITE_MAX


def test_nfl_match_100_pourcent_marche():
    assert equipes.poids_match("NFL", 0.15) == 0.0
    p = equipes.melanger(0.55, 0.80, equipes.poids_match("NFL", 0.15))
    assert abs(p - 0.55) < 1e-12                       # p_bot = probabilité du marché, exactement


def test_autres_sports_inchanges():
    assert equipes.poids_match("NBA", 0.15) == min(1.0, 0.15 + ui.BONUS_POIDS_EQUIPE)
    assert "NBA" not in equipes.POIDS_MODELE_MATCH and "NHL" not in equipes.POIDS_MODELE_MATCH


def test_props_nfl_inchanges():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "equipes.py")).read()
    assert "max(p_m - 0.2, 0.05, p_mod)), poids)" in src   # la ligne des props garde le curseur, pas poids_match
