"""25 déc. : NBA et LNH, premier match de 15 h 10 ou avant = passage du robot et lecture environ 1 h 15 avant."""
import os, sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import juge, oddspapi, robot
TZ = ZoneInfo("America/Toronto")


def _jour(monkeypatch, sport, *heures):
    monkeypatch.setattr(robot, "SPORTS", [sport])
    monkeypatch.setattr(robot, "HEURES_FIXES", (8, 11, 14, 17, 20, 23, 2))
    monkeypatch.delenv("FORCER", raising=False)
    d = [datetime(2026, 12, 26, h, m, tzinfo=TZ) for h, m in heures]
    monkeypatch.setattr(robot, "debuts", lambda sp, x: [x_.astimezone(timezone.utc) for x_ in d])
    return d


def test_toutes_les_heures_de_debut_ont_une_lecture_a_temps(monkeypatch):
    """Pour chaque heure de début, on rejoue la journée du robot (réveil aux 10 min, à n'importe quelle minute) : une lecture fraîche
    doit tomber au moins 1 h avant, avant 18 h."""
    for sport in ("NBA", "LNH"):
        for h, m in ((9, 0), (12, 0), (12, 30), (13, 0), (13, 30), (14, 0), (14, 30), (15, 0), (15, 10), (15, 30), (16, 0), (19, 0), (22, 30)):
            d = _jour(monkeypatch, sport, (h, m))[0]
            for decalage in range(10):
                lues, bon = set(), False
                for k in range(24 * 6):
                    t = datetime(2026, 12, 26, 0, decalage, tzinfo=TZ) + timedelta(minutes=10 * k)
                    if t >= d or not robot.a_ouvrir(t.astimezone(timezone.utc)):
                        continue
                    matin = oddspapi.lecture_du_matin(t, d, sport)
                    if t.hour < 12 and not matin:
                        continue
                    cle = "matin" if matin else oddspapi.periode_lecture(t)
                    if cle not in lues:                    # nouvelle lecture : c'est maintenant qu'on mise
                        lues.add(cle)
                        bon = bon or juge.a_temps(d, t, sport)
                assert bon, (sport, h, m, decalage)


def test_une_seule_lecture_tot_par_jour_et_le_soir_garde_la_sienne(monkeypatch):
    d = _jour(monkeypatch, "LNH", (13, 0), (14, 0), (15, 0), (19, 0))
    ouvre = lambda h, m: bool(robot.a_ouvrir(datetime(2026, 12, 26, h, m, tzinfo=TZ).astimezone(timezone.utc)))
    assert ouvre(11, 40) and not ouvre(12, 15) and ouvre(12, 30)            # 14 h et 15 h : déjà lus avec celui de 13 h
    assert not oddspapi.lecture_du_matin(datetime(2026, 12, 26, 14, 1, tzinfo=TZ), d[2], "LNH")      # 14 h : lecture normale
