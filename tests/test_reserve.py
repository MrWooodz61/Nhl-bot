"""31 déc. : le dernier jour du mois, le bot utilise aussi les 5 lectures gardées de côté (sinon elles sont perdues)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import oddspapi as o
import parallele

U = timezone.utc


@pytest.mark.parametrize("quand,attendu", [
    (datetime(2026, 12, 31, 16, 35, tzinfo=U), 0), (datetime(2026, 12, 31, 23, 59, tzinfo=U), 0),
    (datetime(2027, 1, 1, 0, 1, tzinfo=U), 5),              # 19 h 01 ici : nouveau mois, la réserve revient
    (datetime(2026, 12, 30, 23, 59, tzinfo=U), 5), (datetime(2027, 1, 30, 12, tzinfo=U), 5),
    (datetime(2027, 2, 28, 12, tzinfo=U), 0), (datetime(2028, 2, 28, 12, tzinfo=U), 5), (datetime(2028, 2, 29, 12, tzinfo=U), 0)])
def test_reserve(quand, attendu):
    assert o.reserve(quand) == attendu


@pytest.mark.parametrize("compte,garde,passe", [(243, 5, True), (245, 5, False), (245, 0, True), (249, 0, True), (250, 0, False), (251, 0, False)])
def test_jamais_au_dela_de_la_limite(monkeypatch, compte, garde, passe):
    appels = []
    monkeypatch.setattr(o, "utilisees_ce_mois", lambda: compte)
    monkeypatch.setattr(o, "reserve", lambda: garde)
    monkeypatch.setattr(o, "_compter", lambda *a, **k: None)
    monkeypatch.setattr(o.requests, "get", lambda *a, **k: appels.append(1) or SimpleNamespace(
        status_code=200, headers={}, text="[]", json=lambda: [], raise_for_status=lambda: None))
    if passe:
        o._get("odds", "k")
    else:
        with pytest.raises(RuntimeError):
            o._get("odds", "k")
    assert bool(appels) == passe
    lus = []
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(o, "_recaler", lambda c: None)
    monkeypatch.setattr(o, "_gagnants", lambda *a: lus.append(1) or [{"x": 1}])
    monkeypatch.setattr(o, "_ECHECS", {})

    class D(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 14, 2, tzinfo=tz)
    monkeypatch.setattr(o, "_dt", D)
    o.gagnants("k", "LNH")
    assert bool(lus) == passe
