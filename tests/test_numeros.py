"""24 déc. : les numéros OddsPapi des joueurs sont notés en passant, sans requête de plus."""
import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import pytest
import memoire
import oddspapi as o


def _ev(**joueurs):
    return [{"bookmakerOdds": {"bet365": {"markets": {"7": {"outcomes": {"1": {"players": {
        k.strip("n"): {"playerName": v, "price": 1.9} for k, v in joueurs.items()}}}}}}}}]


@pytest.fixture
def d(monkeypatch):
    disque = {"txt": None, "ecrits": 0}
    monkeypatch.setattr(memoire, "lire", lambda f: (pd.read_csv(io.StringIO(disque["txt"])), "s") if disque["txt"] else (pd.DataFrame(), None))
    monkeypatch.setattr(memoire, "ecrire", lambda f, df, sha: disque.update(txt=df.to_csv(index=False), ecrits=disque["ecrits"] + 1))
    return disque


def test_note_une_seule_fois(d):
    assert o.noter_numeros("NBA", _ev(n55="Avdija, Deni", n0=None, n66="Jokic,  Nikola")) == 2       # « 0 » = pas un joueur
    assert o.noter_numeros("NBA", _ev(n55="Avdija, Deni")) == 0 and d["ecrits"] == 1                # déjà connu : aucune écriture
    assert o.noter_numeros("LNH", _ev(n55="Autre, Joueur")) == 1                                    # même numéro, autre sport
    assert o.noter_numeros("NBA", _ev(n77="Neuf, Joueur")) == 1
    df = pd.read_csv(io.StringIO(d["txt"]))
    assert len(df) == 4 and df.iloc[0]["nom"] == "Avdija, Deni" and list(df.columns) == ["sport", "numero", "nom", "vu_le"]


def test_ne_plante_jamais(d, monkeypatch):
    assert o.noter_numeros("NBA", None) == o.noter_numeros("NBA", [None, {}, {"bookmakerOdds": None}]) == 0
    monkeypatch.setattr(memoire, "lire", lambda f: 1 / 0)
    assert o.noter_numeros("NBA", _ev(n5="A, B")) == 0
    monkeypatch.setattr(memoire, "lire", lambda f: (pd.DataFrame({"x": [1]}), "s"))                 # fichier bizarre : on n'écrase pas
    assert o.noter_numeros("NBA", _ev(n5="A, B")) == 0 and d["ecrits"] == 0


def test_dans_la_vraie_lecture_sans_requete_de_plus(d, monkeypatch):
    appels = []
    monkeypatch.setattr(o, "_get", lambda ch, cle, **p: (appels.append(ch), [dict(_ev(n9="Doe, John")[0], fixtureId=1)])[1])
    monkeypatch.setattr(o, "_ligue", lambda *a: (1, "x")); monkeypatch.setattr(o, "_marches", lambda c: {})
    monkeypatch.setattr(o, "_matchs", lambda *a: {"1": ("A @ B", "B", "A", "2026-12-25T17:00:00Z")})
    o._gagnants.clear()
    assert len(o._gagnants("k", "NFL", "p1")) == 1 and appels == ["odds-by-tournaments"] and "Doe, John" in d["txt"]
    o._gagnants("k", "NFL", "p1"); o._gagnants.clear()
    assert d["ecrits"] == 1
