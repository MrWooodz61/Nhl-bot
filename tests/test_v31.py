"""Tests 3.1 : robot, cotes estimées, enregistrement, NFL, LNH, historique intact."""
import io, json, os, sys
from datetime import datetime, timezone
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui, robot, equipes


class _R(io.BytesIO):
    def __enter__(s): return s
    def __exit__(s, *a): pass


def _espn(dates_nba):
    def fu(req, timeout=0):
        u = req.full_url
        if "api.github.com" in u:
            raise OSError("pas de réseau")
        evs = [{"competitions": [{"date": d}]} for d in dates_nba] if "nba" in u else []
        return _R(json.dumps({"events": evs}).encode())
    return fu


def test_robot_un_seul_passage_complet_par_heure():
    robot.urlopen = _espn([])
    assert robot.a_ouvrir(datetime(2026, 12, 21, 13, 0, tzinfo=timezone.utc)) == robot.SPORTS     # 8 h 00
    assert robot.a_ouvrir(datetime(2026, 12, 21, 13, 10, tzinfo=timezone.utc)) == []             # 8 h 10 : plus de doublon


def test_robot_deux_passages_avant_match():
    robot.urlopen = _espn(["2026-12-22T00:00Z"])                                                   # match à 19 h
    vus = [m for m in range(0, 60, 10) if robot.a_ouvrir(datetime(2026, 12, 21, 23, m, tzinfo=timezone.utc))]
    assert vus == [30, 40]


def test_robot_espn_muet_n_ouvre_rien():
    def panne(req, timeout=0):
        raise OSError("ESPN en panne")
    robot.urlopen = panne
    assert robot.a_ouvrir(datetime(2026, 12, 21, 23, 30, tzinfo=timezone.utc)) == []


def test_robot_anti_doublon(monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "x"); monkeypatch.setenv("GITHUB_REPOSITORY", "a/b"); monkeypatch.setenv("GITHUB_RUN_ID", "2")
    runs = {"workflow_runs": [{"id": 2, "created_at": "2026-12-21T13:03:30Z", "conclusion": None},
                              {"id": 1, "created_at": "2026-12-21T13:00:05Z", "conclusion": "success"}]}
    robot.urlopen = lambda req, timeout=0: _R(json.dumps(runs).encode())
    assert robot.autre_passage_recent() is True          # même tranche :00-:09 -> doublon
    # phase 3 : un passage à :57 ne doit PAS faire sauter le passage complet de :00 (bug trouvé au contre-audit)
    runs["workflow_runs"] = [{"id": 2, "created_at": "2026-12-21T13:00:20Z", "conclusion": None},
                             {"id": 1, "created_at": "2026-12-21T12:57:00Z", "conclusion": "success"}]
    assert robot.autre_passage_recent() is False


def _cand():
    return pd.DataFrame({"p_marche": [0.5, 0.5], "Cote": [110, 110], "Cote mon site": [105, np.nan],
                         "type": ["équipe", "prop"]})


def test_cote_estimee_jamais_presentee_comme_bet365():
    c = ui.sur_mon_site(_cand(), "bet365")
    assert list(c["cote_estimee"]) == [False, True]
    assert c["Book"].iloc[0] == "bet365" and "pas une vraie cote bet365" in c["Book"].iloc[1]


def test_mode_strict_par_defaut():
    assert ui.MODE_COTES == "A"


def test_nombres_cles_nfl_desactives():
    assert equipes.NOMBRES_CLES_NFL is False


def test_valeur_bpm_par_100_possessions():
    import saison_joueurs as S
    a = {"BPM": 8.0, "MPG": 36.0, "G": 20}
    assert abs(S.valeur_joueur_nba(a) - 10.0 * 0.75 * 0.99) < 1e-9


def test_mode_strict_A_bloque_les_cotes_estimees(monkeypatch):
    c = ui.sur_mon_site(_cand(), "bet365")
    monkeypatch.setattr(ui, "mode_cotes", lambda: "A")
    s = ui.seuils_edge(c, 0.03)
    assert s.iloc[0] == 0.03 and s.iloc[1] > 0.5
    monkeypatch.setattr(ui, "mode_cotes", lambda: "B")
    s = ui.seuils_edge(c, 0.03)
    assert abs(s.iloc[1] - 0.05) < 1e-9


def test_champs_enregistres():
    r = pd.Series({"p_marche": 0.4, "p_modele": 0.45, "p_bot": 0.41, "Edge": 0.031, "cote_estimee": True})
    d = ui.champs_suivi(r)
    assert d["p_bot"] == 0.41 and d["edge"] == 0.031 and d["source_cote"] == "estimée" and d["version_code"] == "3.1"


def test_kelly_inchange():
    assert ui.unites(0.376, 174) == 0.5
    assert ui.unites(0.55, -110) == 1.5          # avantage 5 % -> quart de Kelly 1,375 % -> 1,5 u
    assert ui.unites(0.6, -110) == 0.5           # avantage > 12 % : erreur probable, mise minimale


def test_nfl_ecart_somme_et_symetrie():
    p = equipes.proba_ecart_nfl(3.0, -3.0, 13.5)          # favori de 3, ligne -3 : égalité exclue
    q = equipes.proba_ecart_nfl(-3.0, 3.0, 13.5)          # l'autre côté du même pari
    assert abs(p + q - 1) < 1e-9
    assert equipes.proba_ecart_nfl(7, -6.5, 13.5) > equipes.proba_ecart_nfl(7, -7.5, 13.5)


def test_historique_jamais_modifie():
    bk = pd.DataFrame([{"date": "2026-12-20", "date_espn": "20261220", "match": "A @ B", "selection": "A", "cote": 150,
                        "cote_finale": 150, "mise": 10.0, "statut": "En attente", "gain": 0.0, "note": "",
                        "modele": ui.MODELE},
                       {"date": "2026-12-19", "date_espn": "20261219", "match": "C @ D", "selection": "C", "cote": 120,
                        "cote_finale": 120, "mise": 10.0, "statut": "Gagné", "gain": 12.0, "note": "", "modele": "v2"}])
    avant = bk.copy()
    b2, _ = ui.remplacer_picks(bk.copy(), [], lambda r: True, maintien={("A @ B", "A"): 140})
    assert list(b2["statut"]) == list(avant["statut"]) and list(b2["cote"]) == list(avant["cote"])
    assert float(b2.loc[0, "cote_finale"]) == 140.0          # seule la cote de fermeture (CLV) est notée


def test_stats_validation():
    d = pd.DataFrame({"statut": ["Gagné", "Perdu", "Suivi · Gagné", "En attente", "Gagné"],
                      "p_bot": [0.6, 0.4, 0.5, 0.5, np.nan], "p_marche": [0.55, 0.45, 0.5, 0.5, 0.5]})
    r = ui.stats_validation(d)
    assert r["n"] == 3 and r["gagnes"] == 2                       # en attente et sans probabilité exclus
    attendu = -np.mean([np.log(0.6), np.log(0.6), np.log(0.5)])
    assert abs(r["ll_p_bot"] - attendu) < 1e-9
