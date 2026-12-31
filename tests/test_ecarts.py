"""Test « meilleur site » (31 déc.) : calculs, deuxième lecture, durée, règlement. Aucune vraie requête."""
import csv
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1]))
import ecarts as E
import surveille as S
from test_surveille import SITES, STABLES, Monde, bouge, lignes

T0 = datetime(2026, 12, 28, 22, 0, tzinfo=timezone.utc)
DEB = datetime(2026, 12, 29, 0, 30, tzinfo=timezone.utc)
M = {"a": ("Grizzlies @ Lakers", DEB, "Los Angeles Lakers")}


def ev(**sites):
    return [lignes("a", {s: {"Austin Reaves": v} for s, v in sites.items()})]


def ec(evts):
    return E.ecarts(E.tableau(evts, S), S)


def test_ecart_calcule_a_la_main():
    d = ec(ev(pinnacle=(18.5, -110, -110), bet99=(18.5, 115, -140)))
    (k, v), = d.items()
    assert k == ("a", "player_points", "austin reaves", 18.5, "plus", "bet99")
    assert v["cote"] == pytest.approx(2.15) and v["p"] == pytest.approx(0.5) and v["edge"] == pytest.approx(0.075)


def test_cote_du_moins_de():
    (k, v), = ec(ev(pinnacle=(4.5, 120, -140), miseojeu=(4.5, 100, 100))).items()
    a, b = 1 / 2.2, 1 / (1 + 100 / 140)
    assert k[4:] == ("moins", "miseojeu") and v["p"] == pytest.approx(b / (a + b)) and v["edge"] == pytest.approx(2 * b / (a + b) - 1)


@pytest.mark.parametrize("sites", [
    dict(pinnacle=(18.5, -110, -110), bet99=(18.5, 102, -125)),        # 1 % seulement
    dict(pinnacle=(18.5, -110, -110), bet99=(17.5, 130, -160)),        # pas la même ligne
    dict(pinnacle=(18.0, -110, -110), bet99=(18.0, 130, -160)),        # ligne entière
    dict(fanduel=(18.5, -110, -110), bet99=(18.5, 130, -160)),         # pas de Pinnacle
    dict(pinnacle=(18.5, -110, -110), fanduel=(18.5, 130, -160)),      # Jérémy n'y parie pas
    dict(pinnacle=(18.5, -300, 240), bet99=(18.5, -200, 160)),         # cote trop basse
    dict(pinnacle=(18.5, -110, -110), elabet=(18.5, 130, -160)),       # la copie de Bet99 n'est pas Bet99
])
def test_pas_un_ecart(sites):
    assert ec(ev(**sites)) == {}


def test_les_autres_sites_sans_copies_ni_bruyants():
    d = ec(ev(pinnacle=(18.5, -110, -110), bet99=(18.5, 115, -140), elabet=(18.5, 115, -140), fanduel=(18.5, -110, -110),
              draftkings=(18.5, -110, -110), courtside=(18.5, -110, -110), kalshi=(18.5, 300, -500), betmgm=(18.5, -120, 100)))
    (v,) = d.values()
    assert v["n_autres"] == 3 and v["p_autres"] == pytest.approx(0.5)


def carnet(tmp):
    return E.Carnet(str(tmp))


BON = dict(pinnacle=(18.5, -110, -110), bet99=(18.5, 115, -140))
FINI = dict(pinnacle=(18.5, -120, 100), bet99=(18.5, -110, -110))


def test_vu_une_seule_fois_n_est_pas_confirme(tmp_path):
    c = carnet(tmp_path)
    c.noter(ev(**BON), M, T0, S); c.noter(ev(**FINI), M, T0 + timedelta(minutes=5), S)
    r, = c.lignes
    assert r["confirme_a"] == "" and r["cote"] == "" and r["minutes"] == 5
    assert "1 vus, 0 confirmés" in E.bilan(c.lignes)


def test_confirme_garde_la_deuxieme_cote_la_duree_et_la_fin(tmp_path):
    c = carnet(tmp_path)
    c.noter(ev(**BON), M, T0, S)
    c.noter(ev(pinnacle=(18.5, -110, -110), bet99=(18.5, 110, -135)), M, T0 + timedelta(minutes=5), S)
    c.noter(ev(**FINI), M, T0 + timedelta(minutes=10), S)
    r, = c.lignes
    p = (120 / 220) / (120 / 220 + 0.5)
    assert r["cote_vue"] == 2.15 and r["cote"] == 2.1 and r["edge"] == 0.05 and r["minutes"] == 10
    assert r["p_fin"] == pytest.approx(p, abs=1e-4) and r["edge_fin"] == pytest.approx(2.1 * p - 1, abs=1e-3)


def test_un_autre_relais_reprend_le_meme_pari(tmp_path):
    c = carnet(tmp_path); c.noter(ev(**BON), M, T0, S); c.sauver()
    c2 = carnet(tmp_path); c2.noter(ev(**BON), M, T0 + timedelta(minutes=5), S); c2.sauver()
    l = list(csv.DictReader(open(tmp_path / E.FICHIER, encoding="utf-8")))
    assert len(l) == 1 and l[0]["confirme_a"] and list(l[0]) == E.COLS


def test_parti_puis_revenu(tmp_path):
    c = carnet(tmp_path)
    for i, x in enumerate((BON, FINI, BON, BON, FINI, BON, BON)):
        c.noter(ev(**x), M, T0 + timedelta(minutes=5 * i), S)
    r, = c.lignes
    assert r["confirme_a"].startswith("2026-12-28T17:15") and r["retours"] == 2 and r["minutes"] == 10


def test_encore_la_au_debut_du_match(tmp_path):
    c = carnet(tmp_path)
    c.noter(ev(**BON), M, DEB - timedelta(minutes=30), S); c.noter(ev(**BON), M, DEB - timedelta(minutes=5), S)
    c.noter([], {}, DEB + timedelta(minutes=5), S)
    assert c.lignes[0]["minutes"] == 30


def test_trop_beau_mis_a_part(tmp_path):
    c = carnet(tmp_path); x = dict(pinnacle=(18.5, -110, -110), bet99=(18.5, 160, -200))
    c.noter(ev(**x), M, T0, S); c.noter(ev(**x), M, T0 + timedelta(minutes=5), S)
    assert c.lignes[0]["louche"] == "oui" and "0 confirmés" in E.bilan(c.lignes)


@pytest.mark.parametrize("pts,minutes,attendu,gain", [(19, 30, "Gagné", 1.15), (18, 30, "Perdu", -1), (0, 0, "Annulé", 0)])
def test_reglement(tmp_path, pts, minutes, attendu, gain):
    c = carnet(tmp_path); c.noter(ev(**BON), M, T0, S); c.noter(ev(**BON), M, T0 + timedelta(minutes=5), S)
    saison = [{"id": 1, "debut": "2026-12-28 19:30:00-05:00", "etat": "post", "nom_dom": "Los Angeles Lakers"}]
    j = [{"match_id": "1", "joueur": "Austin Reaves", "MIN": minutes, "PTS": pts, "REB": 1, "AST": 1, "3PT": 1}]
    assert c.regler([{**saison[0], "etat": "in"}], j) == 0
    assert c.regler(saison, j) == 1 and (c.lignes[0]["resultat"], c.lignes[0]["gain"]) == (attendu, gain)
    assert c.regler(saison, j) == 0


# ---- dans la vraie boucle de surveillance

def test_dans_la_surveillance_sans_requete_de_plus_ni_alerte(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"; a.mkdir(); b.mkdir()
    m0 = Monde(a); m0.surv().marcher()
    m = Monde(b); bouge(m, m.t + 3600, ["bet99"], neuf=(18.5, 115, -140)); m.surv().marcher()
    assert len(m.propline()) == len(m0.propline()) and m.envois == []
    l = list(csv.DictReader(open(b / E.FICHIER, encoding="utf-8")))
    assert len(l) == 1 and l[0]["site"] == "bet99" and l[0]["confirme_a"] and l[0]["cote"] == "2.15"
    assert not (a / E.FICHIER).exists()


def test_une_erreur_du_test_n_empeche_jamais_une_alerte(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "tableau", lambda *a: 1 / 0)
    m = Monde(tmp_path); bouge(m, m.t + 3600, STABLES); m.surv().marcher()
    assert len(m.envois) == 1


def test_un_fichier_abime_n_empeche_jamais_une_alerte(tmp_path):
    (tmp_path / E.FICHIER).write_bytes(b"\xff\xfe\x00jour,match\n\xff")
    m = Monde(tmp_path); bouge(m, m.t + 3600, STABLES); m.surv().marcher()
    assert len(m.envois) == 1


# ---- journal des cotes de Pinnacle

def test_journal_une_ligne_par_changement(tmp_path):
    j = E.Journal(str(tmp_path))
    assert j.noter(ev(**BON), M, T0, S) == 1 and j.noter(ev(**BON), M, T0 + timedelta(minutes=5), S) == 0
    j.sauver(); j = E.Journal(str(tmp_path))                 # un autre relais
    assert j.noter(ev(**BON), M, T0 + timedelta(minutes=10), S) == 0
    assert j.noter(ev(**FINI), M, T0 + timedelta(minutes=15), S) == 1
    assert [(r["heure"], float(r["plus"]), float(r["moins"])) for r in j.lignes] == [("17:00", 1.909, 1.909), ("17:15", 1.833, 2.0)]


def test_journal_sans_pinnacle_ou_match_commence(tmp_path):
    j = E.Journal(str(tmp_path))
    assert j.noter(ev(bet99=(18.5, -110, -110)), M, T0, S) == 0 and j.noter(ev(**BON), {}, T0, S) == 0 and j.sauver() is False


def test_journal_garde_21_jours(tmp_path):
    j = E.Journal(str(tmp_path))
    for i in range(30):
        j.noter(ev(**BON), {"a": (M["a"][0], DEB + timedelta(days=i), "x")}, T0 + timedelta(days=i), S)
    j.sauver()
    assert len({r["jour"] for r in j.lignes}) == 21
