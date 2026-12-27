"""27 déc. : le robot attend les nouvelles cotes quand les siennes sont trop vieilles (26 déc., 14 h 11 : 3 paris LNH pas notés)."""
import os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import pytest
import parallele, ui

VIEUX, NEUF = pd.DataFrame({"c": [1]}), pd.DataFrame({"c": [2]})


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setattr(parallele, "_session", lambda: "s1")
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "restantes", lambda: 800)
    monkeypatch.setattr(parallele, "est_robot", lambda: True)
    parallele._MAGASIN.clear(); parallele._EN_COURS.clear(); parallele.nouvelle_page()
    yield monkeypatch
    fin = time.time() + 3
    while parallele._EN_COURS and time.time() < fin:      # laisse finir les demandes du test
        time.sleep(0.05)
    parallele._MAGASIN.clear(); parallele._EN_COURS.clear()


def fonction(age_min, delai=0.4):
    appels = []

    @parallele.en_arriere_plan(ttl=900)
    def cotes(jour):
        appels.append(jour)
        time.sleep(delai)
        return NEUF
    cotes("j")                                    # premier chargement
    k = next(iter(parallele._MAGASIN))
    parallele._MAGASIN[k] = (time.time() - age_min * 60, VIEUX)
    appels.clear(); parallele.nouvelle_page()
    return cotes, appels


def test_robot_attend_les_nouvelles(page):
    f, appels = fonction(150)
    assert f("j")["c"][0] == 2 and appels == ["j"] and parallele.cotes_vieilles() is None


def test_jeremy_nattend_pas(page):
    page.setattr(parallele, "est_robot", lambda: False)
    f, _ = fonction(150)
    t = time.time()
    assert f("j")["c"][0] == 1 and time.time() - t < 0.3 and parallele.cotes_vieilles() > 100


def test_un_peu_vieilles_pas_dattente(page):
    f, _ = fonction(20)
    t = time.time()
    assert f("j")["c"][0] == 1 and time.time() - t < 0.3 and parallele.cotes_vieilles() is None


@pytest.mark.parametrize("panne", [True, False])
def test_panne_rien_nest_note(page, panne):
    """PropLine plante ou répond vide : le robot garde les vieilles cotes et la barrière (rien n'est noté) reste en place."""
    etat = {"n": 0}

    @parallele.en_arriere_plan(ttl=900)
    def cotes(jour):
        etat["n"] += 1
        if etat["n"] == 1:
            return VIEUX
        if panne:
            raise RuntimeError("panne")
        return pd.DataFrame()
    cotes("j")
    k = next(iter(parallele._MAGASIN))
    parallele._MAGASIN[k] = (time.time() - 9000, VIEUX)
    parallele.nouvelle_page()
    assert cotes("j")["c"][0] == 1 and etat["n"] == 2 and parallele.cotes_vieilles() > 100


def test_attente_limitee(page):
    page.setattr(parallele, "ATTENTE_ROBOT", 0.3)
    f, _ = fonction(150, delai=0.9)
    t = time.time()
    assert f("j")["c"][0] == 1 and time.time() - t < 0.8 and parallele.cotes_vieilles() > 100
    time.sleep(0.9)


def test_deja_en_cours_une_seule_demande(page):
    f, appels = fonction(150)
    fils = [threading.Thread(target=f, args=("j",)) for _ in range(3)]
    [x.start() for x in fils]; [x.join() for x in fils]
    assert appels == ["j"]


def test_forfait_presque_vide_respecte(page):
    page.setattr(parallele, "restantes", lambda: 100)
    f, appels = fonction(45)
    assert f("j")["c"][0] == 1 and appels == []


def test_est_robot_faux_hors_page():
    assert parallele.est_robot() is False


class Place:
    def __init__(self, sortie): self.s = sortie
    def markdown(self, t, **k): self.s.append(t)


def test_message_corrige_seulement_avec_des_paris(monkeypatch):
    s = []
    monkeypatch.setattr(ui.st, "empty", lambda: Place(s))
    monkeypatch.setattr(ui, "_session", lambda: "s1")
    monkeypatch.setattr(ui, "PAUSE_MISES", False)
    ui.vide("Le marché est juste", "Aucun pari ne passe les règles. Les plus proches :")
    assert "Aucun pari ne passe" in s[-1] and len(s) == 1
    ui.aucun_autre_pari()
    assert "Aucun autre pari" in s[-1] and "Aucun pari ne passe" not in s[-1]
    n = len(s); ui.aucun_autre_pari()
    assert len(s) == n
