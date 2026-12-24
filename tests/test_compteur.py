"""24 déc. : le compteur OddsPapi suit le VRAI compte (133 au lieu de 73)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace

import pandas as pd
import pytest
import requests

import memoire
import oddspapi as o


@pytest.fixture
def monde(monkeypatch):
    m = SimpleNamespace(df=pd.DataFrame([{"mois": "2026-12", "requetes": 73}]), reel=133, mois="2026-12", appels=[], code=200, ecrits=0)

    def ecrire(f, df, sha):
        m.df, m.ecrits = pd.read_csv(__import__("io").StringIO(df.to_csv(index=False))), m.ecrits + 1

    def get(url, params=None, timeout=0):
        m.appels.append(url.rsplit("/", 1)[1])
        if m.code == "panne":
            raise requests.ConnectionError("https://api.oddspapi.io/v4/account?apiKey=SECRET")
        return SimpleNamespace(status_code=m.code, headers={}, text="", json=lambda: {"api_key": "SECRET", "subscriptions": [
            {"is_active": False, "request_count": 9}, {"is_active": True, "request_count": m.reel, "request_limit": 250}]})
    monkeypatch.setattr(memoire, "lire", lambda f: (m.df.copy(), "s"))
    monkeypatch.setattr(memoire, "ecrire", ecrire)
    monkeypatch.setattr(o.requests, "get", get)
    monkeypatch.setattr(o, "_mois", lambda: m.mois)
    monkeypatch.setattr(o, "_CACHE_COMPTE", {})
    monkeypatch.setattr(o, "_RECALE", {"t": 0.0})
    return m


def _vider(m):
    o._RECALE["t"] = 0.0; o._CACHE_COMPTE.clear()


def test_recale_sur_le_vrai_compte(monde, capsys):
    o._recaler("k")
    assert o.utilisees_ce_mois() == 133 and monde.appels == ["account"]
    o._recaler("k")
    assert monde.appels == ["account"]                    # au plus aux 10 minutes
    o._compter(1); o._compter(1); o._CACHE_COMPTE.clear()
    assert o.utilisees_ce_mois() == 135                   # entre deux lectures, on continue de compter
    monde.reel = 135; n = monde.ecrits; _vider(monde); o._recaler("k")
    assert monde.ecrits == n and o.utilisees_ce_mois() == 135      # déjà juste : rien à écrire
    assert "SECRET" not in capsys.readouterr().out


@pytest.mark.parametrize("code", [500, 401, "panne"])
def test_lecture_ratee_garde_notre_compteur(monde, code, capsys):
    monde.code = code; o._recaler("k")
    assert o.utilisees_ce_mois() == 73 and monde.ecrits == 0 and "SECRET" not in capsys.readouterr().out


def test_nouveau_mois_remis_a_zero_chez_eux(monde):
    o._recaler("k"); monde.mois, monde.reel = "2027-01", 2; _vider(monde); o._recaler("k")
    assert o.utilisees_ce_mois() == 2 and list(monde.df["requetes"]) == [133, 2]
    monde.reel = 40; _vider(monde); o._recaler("k")
    assert o.utilisees_ce_mois() == 40


def test_nouveau_mois_total_jamais_remis_a_zero(monde):
    """Leur documentation n'est pas claire : si le total continue (240, 241…), le bot ne doit pas se bloquer en janvier."""
    monde.reel = 240; o._recaler("k"); monde.mois, monde.reel = "2027-01", 241; _vider(monde); o._recaler("k")
    assert o.utilisees_ce_mois() == 0
    o._compter(1); monde.reel = 262; _vider(monde); o._recaler("k")
    assert list(monde.df["base"]) == [0, 241]
    assert o.utilisees_ce_mois() == 21


def test_trop_vite_n_est_pas_forfait_epuise(monde, monkeypatch):
    rep = iter([SimpleNamespace(status_code=429, headers={}, text='{"error":"RATE_LIMITED"}', json=lambda: {}),
                SimpleNamespace(status_code=200, headers={}, text="[]", json=lambda: [1])])
    monkeypatch.setattr(o.requests, "get", lambda *a, **k: next(rep)); monkeypatch.setattr(o.time, "sleep", lambda s: None)
    assert o._get("odds", "k") == [1] and o.utilisees_ce_mois() == 75
    monkeypatch.setattr(o.requests, "get", lambda *a, **k: SimpleNamespace(status_code=429, headers={}, text="REQUEST_LIMIT_EXCEEDED"))
    with pytest.raises(RuntimeError, match="épuisé"):
        o._get("odds", "k")
    assert o.utilisees_ce_mois() == o.LIMITE_MOIS
