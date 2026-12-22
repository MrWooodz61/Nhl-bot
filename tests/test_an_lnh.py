import pandas as pd
import an_lnh


def _pbp():
    # 1re période : AN du domicile (MTL) de 2:00 à 4:00, puis égalité numérique
    jeux = [
        {"sortOrder": 1, "timeInPeriod": "00:00", "periodDescriptor": {"number": 1}, "situationCode": "1551"},
        {"sortOrder": 2, "timeInPeriod": "02:00", "periodDescriptor": {"number": 1}, "situationCode": "1451"},
        {"sortOrder": 3, "timeInPeriod": "04:00", "periodDescriptor": {"number": 1}, "situationCode": "1551"},
        {"sortOrder": 4, "timeInPeriod": "20:00", "periodDescriptor": {"number": 1}, "situationCode": "1551"},
    ]
    return {"homeTeam": {"abbrev": "MTL"}, "awayTeam": {"abbrev": "TOR"}, "plays": jeux}


def _shift(pid, prenom, nom, eq, debut, fin):
    return {"typeCode": 517, "period": 1, "playerId": pid, "firstName": prenom, "lastName": nom,
            "teamAbbrev": eq, "startTime": debut, "endTime": fin}


def test_intervalles_et_parts():
    av = an_lnh.intervalles_an(_pbp())
    assert av["MTL"] == [(120, 240)] and av["TOR"] == []
    sh = {"data": [_shift(1, "Cole", "Caufield", "MTL", "01:30", "03:00"),   # 60 s d'AN
                   _shift(2, "Josh", "Anderson", "MTL", "05:00", "06:00"),   # 0 s
                   _shift(3, "Auston", "Matthews", "TOR", "02:00", "03:00")]}
    l = {x["nom"]: x for x in an_lnh.lignes_match(10, _pbp(), sh)}
    assert l["colecaufield"]["pp"] == 60 and l["colecaufield"]["pp_equipe"] == 120
    assert l["joshanderson"]["pp"] == 0
    p = an_lnh.parts(pd.DataFrame(list(l.values())))
    assert abs(p["colecaufield"] - 0.5) < 1e-9 and p["joshanderson"] == 0.0


def test_shifts_manquants_ignores():
    assert an_lnh.lignes_match(10, _pbp(), {"data": []}) == []


def test_mise_a_jour_lit_seulement_les_manquants():
    sai = pd.DataFrame({"date": ["2026-12-19", "2026-12-20"], "id": [10, 11], "dom": ["MTL", "MTL"],
                        "vis": ["TOR", "BOS"]})
    lus = []
    def get_json(url):
        lus.append(url)
        return _pbp() if "play-by-play" in url else {"data": []}
    cache = pd.DataFrame([{"game": 10, "equipe": "MTL", "nom": "x", "pp": 0, "pp_equipe": 0}])
    c, change = an_lnh.mettre_a_jour(cache, sai, {"MTL"}, get_json)
    assert change and all("/11/" in u or "=11" in u for u in lus)
    assert 11 in set(c["game"].astype(int))          # ligne vide gardée : pas redemandé au prochain passage
    _, change2 = an_lnh.mettre_a_jour(c, sai, {"MTL"}, get_json)
    assert not change2


def test_correction_raisonnable():
    assert an_lnh.p_corrigee(0.5, 0.6) > an_lnh.p_corrigee(0.5, 0.0)
    assert 0.0 < an_lnh.p_corrigee(0.9, 1.0) < 1.0
