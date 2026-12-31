"""22 déc. : la lecture bet365 du soir est une VRAIE requête, et une vieille cote ne donne jamais de mise."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import oddspapi
import parallele
import ui

TZ = ZoneInfo("America/Toronto")
H = lambda h, m=0, j=22: datetime(2026, 12, j, h, m, tzinfo=TZ)


@pytest.fixture
def api(monkeypatch):
    """Vraie fonction gagnants() et vrai cache Streamlit ; seul le réseau est remplacé."""
    etat = {"heure": H(14, 4), "appels": []}

    class Horloge(datetime):
        @classmethod
        def now(cls, tz=None):
            return etat["heure"]

    def _get(chemin, cle, **p):
        etat["appels"].append((chemin, p.get("bookmakers")))
        return [{"fixtureId": 1, "bookmakerOdds": {}}]
    monkeypatch.setattr(oddspapi, "_dt", Horloge)
    monkeypatch.setattr(oddspapi, "_get", _get)
    monkeypatch.setattr(oddspapi, "_ligue", lambda *a: (1, "x"))
    monkeypatch.setattr(oddspapi, "_marches", lambda c: {})
    monkeypatch.setattr(oddspapi, "_matchs", lambda *a: {"1": ("A @ B", "B", "A", "2026-12-23T00:00:00Z")})
    monkeypatch.setattr(oddspapi, "utilisees_ce_mois", lambda: 58)
    monkeypatch.setattr(oddspapi, "_recaler", lambda cle: None)
    oddspapi._ECHECS.clear(); oddspapi._gagnants.clear()
    yield etat
    oddspapi._gagnants.clear()


def _n(etat, site):
    return sum(s == site for _, s in etat["appels"])


@pytest.mark.parametrize("sport", ["LNH", "NBA", "NFL"])
def test_deux_vraies_requetes_bet365_par_jour(api, sport):
    a = oddspapi.gagnants("k", sport); oddspapi.gagnants("k", sport)
    assert _n(api, "bet365") == 1                                    # même période : cache
    api["heure"] = H(17, 5); b = oddspapi.gagnants("k", sport)
    assert _n(api, "bet365") == 1 and oddspapi.lu_le(b) == oddspapi.lu_le(a)      # le cache garde l'heure d'origine
    assert round(oddspapi.age_min(b, H(17, 5))) == 181
    api["heure"] = H(18, 25); c = oddspapi.gagnants("k", sport); oddspapi.gagnants("k", sport)
    assert _n(api, "bet365") == 2 and oddspapi.age_min(c, H(18, 30)) == 5         # le soir : NOUVELLE requête
    api["heure"] = H(14, 0, 23); oddspapi.gagnants("k", sport)
    assert _n(api, "bet365") == 3                                    # le lendemain aussi


def test_pinnacle_reste_a_une_requete_par_jour(api):
    oddspapi.gagnants("k", "NBA", "pinnacle"); api["heure"] = H(19); oddspapi.gagnants("k", "NBA", "pinnacle")
    assert _n(api, "pinnacle") == 1


def test_limite_du_mois_respectee(api, monkeypatch):
    monkeypatch.setattr(oddspapi, "reserve", lambda: 5)
    monkeypatch.setattr(oddspapi, "utilisees_ce_mois", lambda: oddspapi.LIMITE_MOIS - 5)
    assert oddspapi.gagnants("k", "NBA") == [] and api["appels"] == []


def test_age_inconnu():
    assert oddspapi.age_min([]) is None and oddspapi.age_min([{"lu_le": "?"}]) is None and oddspapi.age_min([{}]) is None


def test_vieille_cote_refusee():
    c = pd.DataFrame({"Book": ["bet365", "bet365 (cote typique)", "miseojeu"]})
    assert ui.cote_perimee(c, 5).tolist() == [False] * 3 and ui.cote_perimee(c, 30).tolist() == [False] * 3
    for age in (31, 181, None, -5):                                  # vieille, inconnue, ou horloge impossible
        assert ui.cote_perimee(c, age).tolist() == [True, False, False]


def test_heure_enregistree_avec_le_pari():
    c = ui.champs_suivi(pd.Series({"Book": "bet365", "lu_bet365": "2026-12-22T18:25:00-05:00"}))
    assert c["lu_bet365"] == "2026-12-22T18:25:00-05:00"


# ---------------------------------------------------------------- aucun pari CRÉÉ dans les situations refusées
MAINTENANT = datetime.now(TZ)
il_y_a = lambda m: (MAINTENANT - timedelta(minutes=m)).isoformat()
BON = {"date": "2026-12-22", "match": "A @ B", "selection": "B", "marche": "Gagnant", "cote": 120, "mise": 10.0,
       "statut": "En attente", "gain": 0.0, "source_cote": "bet365"}


def _creer(monkeypatch, **k):
    monkeypatch.setattr(ui, "PAUSE_MISES", False)            # la pause ne doit pas cacher un défaut
    monkeypatch.setattr(ui, "mode_cotes", lambda: "A")
    monkeypatch.setattr(ui, "notifier", lambda *a: None)
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: None)
    bk = pd.DataFrame([{**BON, "match": "X @ Y", "statut": "Gagné", "modele": ui.MODELE}])
    return len(ui.remplacer_picks(bk, [{**BON, **k}], lambda r: True)[0]) - 1


def test_cote_fraiche_cree_le_pari(monkeypatch):
    assert _creer(monkeypatch, lu_bet365=il_y_a(5)) == 1 and _creer(monkeypatch, lu_bet365=il_y_a(29)) == 1


@pytest.mark.parametrize("cas", [
    dict(lu_bet365=il_y_a(31)), dict(lu_bet365=il_y_a(181)), dict(), dict(lu_bet365=None), dict(lu_bet365=float("nan")),
    dict(lu_bet365="pas une heure"), dict(lu_bet365="2026-12-22T18:25:00"), dict(lu_bet365=il_y_a(-10)),
    dict(lu_bet365=il_y_a(5), source_cote="estimée"), dict(lu_bet365=il_y_a(5), source_cote=None),
    dict(lu_bet365=il_y_a(5), source_cote="bet365 (cote typique)"), dict(lu_bet365=il_y_a(5), cote=None),
    dict(lu_bet365=il_y_a(5), cote=float("nan"))],
    ids=["31 min", "181 min", "heure absente", "heure None", "heure NaN", "heure invalide", "sans fuseau", "heure future",
         "estimée", "source absente", "mal identifiée", "cote absente", "cote NaN"])
def test_aucun_pari_cree(monkeypatch, cas):
    assert _creer(monkeypatch, **cas) == 0


def test_marche_absent_ou_ligne_differente_aucune_cote():
    l = {"type": "playertotals-shots", "prop": True, "joueur": "Suzuki, Nick", "ligne": 2.5, "issue": "Over", "prix": 2.0}
    lst = [{"noms": ("Montreal Canadiens", "Toronto Maple Leafs"), "lignes": [l], "jour": "2026-12-22"}]
    f = lambda j="Nick Suzuki", m="shots_on_goal", plus=True, x=2.5, jour="2026-12-22": oddspapi.cote_prop(
        lst, "Montreal Canadiens", "Toronto Maple Leafs", j, m, plus, x, jour)
    assert f() == 100
    assert f(x=3.5) is None and f(m="points_1plus") is None and f(plus=False) is None
    assert f(j="Cole Caufield") is None and f(jour="2026-12-24") is None


def test_deux_passages_simultanes_une_seule_requete(api, monkeypatch):
    import threading
    import time
    vrai = oddspapi._get
    monkeypatch.setattr(oddspapi, "_get", lambda *a, **k: (time.sleep(0.2), vrai(*a, **k))[1])
    api["heure"] = H(18, 25)
    recus = []
    fils = [threading.Thread(target=lambda: recus.append(oddspapi.gagnants("k", "NBA"))) for _ in range(4)]
    [t.start() for t in fils]; [t.join() for t in fils]
    assert _n(api, "bet365") == 1 and len({oddspapi.lu_le(r) for r in recus}) == 1 and len(recus) == 4


def test_les_deux_moteurs_controlent_l_age():
    import pathlib
    r = pathlib.Path(__file__).resolve().parent.parent
    for f in ("app.py", "equipes.py"):
        t = r.joinpath(f).read_text(encoding="utf-8")
        assert t.count("ui.cote_perimee(cand, ") == 1 and t.index("ui.cote_perimee(cand, ") < t.index({"app.py": "ok = cand[(cand[\"Cote\"]", "equipes.py": "passe = ((cand[\"Cote\"]"}[f])


# ---- 23 et 25 déc. : lecture environ 1 h 15 avant le premier match de l'après-midi
def test_match_de_midi(api, monkeypatch):
    g = lambda **k: oddspapi.gagnants("k", "NBA", prochain=H(12, 0, 25), **k)
    monkeypatch.setattr(oddspapi, "_matchs", lambda *a: {"1": ("SA @ NY", "New York Knicks", "San Antonio Spurs", "2026-12-25T17:00:00Z"),
                                                         "2": ("MIA @ BOS", "Boston Celtics", "Miami Heat", "2026-12-25T19:30:00Z"),
                                                         "3": ("A @ B", "B", "A", None)})
    vrai = oddspapi._get
    monkeypatch.setattr(oddspapi, "_get", lambda *a, **p: (vrai(*a, **p), [{"fixtureId": i, "bookmakerOdds": {}} for i in (1, 2, 3)])[1])
    for h, m in ((8, 0), (10, 30)):                                  # trop tôt : aucune requête
        api["heure"] = H(h, m, 25); assert g() == []
    assert _n(api, "bet365") == 0
    api["heure"] = H(10, 41, 25); a = g()
    assert [e["noms"][0] for e in a] == ["New York Knicks", "Boston Celtics"] and _n(api, "bet365") == 1      # midi et 14 h 30
    api["heure"] = H(10, 57, 25); b = g()                                     # 2e passage : même lecture, encore fraîche
    assert _n(api, "bet365") == 1 and oddspapi.age_min(b, H(10, 57, 25)) == 16 <= ui.AGE_MAX_BET365
    for h, m, p in ((11, 1, (12, 0)), (11, 40, (12, 0)), (13, 20, (14, 30)), (13, 56, (14, 30))):      # aucune requête de plus avant 14 h
        api["heure"] = H(h, m, 25); oddspapi.gagnants("k", "NBA", prochain=H(*p, 25))
    assert _n(api, "bet365") == 1
    api["heure"] = H(14, 1, 25); c = oddspapi.gagnants("k", "NBA", prochain=H(14, 30, 25))
    assert _n(api, "bet365") == 2 and len(c) == 3 and oddspapi.age_min(c, H(14, 1, 25)) == 0      # l'après-midi reste pareille
    api["heure"] = H(19, 30, 25); oddspapi.gagnants("k", "NBA", prochain=H(20, 0, 25))
    assert _n(api, "bet365") == 3                                             # le soir aussi


@pytest.mark.parametrize("maintenant, prochain, attendu", [
    (H(11, 25), H(12), True), (H(11, 40), H(12, 15), True), (H(10, 30), H(12), False),
    (H(11, 55), H(13), True), (H(12, 0), H(12, 15), True), (H(13, 40), H(15), True), (H(13, 50), H(15, 30), False), (H(14, 0), H(15), False), (H(8, 55), H(9, 30), True), (H(11, 25), None, False), (H(12, 5), H(12), False)])
def test_quand_lire_le_matin(maintenant, prochain, attendu):
    assert oddspapi.lecture_du_matin(maintenant, prochain) is attendu


def test_sans_match_de_midi_rien_ne_change(api):
    api["heure"] = H(11, 26)
    assert oddspapi.gagnants("k", "NBA") == [] and oddspapi.gagnants("k", "NBA", prochain=H(19)) == [] and api["appels"] == []
