"""22 déc. : plafonds d'argent par sport. La prise de données n'est pas réduite."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import parallele
import ui

J = "2026-12-23"


def pari(i, mise=30.0, match=None, **k):
    return {"date": J, "match": match or f"A{i} @ B{i}", "selection": f"Joueur {chr(65 + i)} plus de 0.5", "marche": "points_1plus", "cote": 120,
            "mise": mise, "statut": "En attente", "gain": 0.0, "source_cote": "bet365",
            "lu_bet365": datetime.now(ZoneInfo("America/Toronto")).isoformat(), **k}


def regle(gain, date="2026-12-22", statut=None, mise=10.0, modele=None, match="X @ Y"):
    return {**pari(9, mise, match), "date": date, "statut": statut or ("Gagné" if gain > 0 else "Perdu"), "gain": gain,
            "modele": modele or ui.MODELE, "note": ""}


VIDE = pd.DataFrame([regle(0.0, "2026-12-01", modele="v2")])


def test_plafond_match_puis_jour():
    garde, hors = ui.limiter_mises(VIDE, [pari(i) for i in range(6)])
    assert [d["mise"] for d in garde] == [20.0, 20.0, 10.0]          # 2 % par match, 5 % pour la journée
    assert len(hors) == 3 and [d["mise"] for d in hors] == [30.0] * 3        # la mise voulue reste notée


def test_meme_match_additionne():
    garde, hors = ui.limiter_mises(VIDE, [pari(0, 15.0, "M @ N"), pari(1, 15.0, "M @ N"), pari(2, 5.0, "M @ N")])
    assert [d["mise"] for d in garde] == [15.0, 5.0] and len(hors) == 1


def test_un_pari_deja_regle_aujourd_hui_compte_encore():
    bk = pd.DataFrame([regle(20.0, J, mise=20.0, match=f"P{i} @ Q{i}") for i in range(2)])
    garde, _ = ui.limiter_mises(bk, [pari(0), pari(1)])
    assert sum(d["mise"] for d in garde) == 10.0


@pytest.mark.parametrize("gain, base", [(-200.0, 800.0), (300.0, 1000.0), (0.0, 1000.0), (-1500.0, 0.0)])
def test_base_la_plus_petite_des_deux(gain, base):
    bk = pd.DataFrame([regle(gain), regle(-500.0, J), regle(-500.0, modele="v2")])      # aujourd'hui et archives : ignorés
    assert ui.base_plafond(bk, J) == base


def test_bankroll_en_baisse_plafond_en_baisse():
    garde, _ = ui.limiter_mises(pd.DataFrame([regle(-200.0)]), [pari(i) for i in range(6)])
    assert sum(d["mise"] for d in garde) <= 40.0 and max(d["mise"] for d in garde) <= 16.0


def _robot(monkeypatch, bk, nouveaux):
    monkeypatch.setattr(ui, "PAUSE_MISES", False)
    monkeypatch.setattr(ui, "mode_cotes", lambda: "A")
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: None)
    recus = []
    monkeypatch.setattr(ui, "notifier", lambda a, f: recus.extend(a))
    return ui.remplacer_picks(bk, nouveaux, lambda r: True)[0], recus


def test_aucune_donnee_perdue_et_aucun_doublon(monkeypatch):
    n = [pari(i) for i in range(6)]
    bk, recus = _robot(monkeypatch, VIDE, n)
    jour = bk[bk["date"] == J]
    assert len(jour) == 6 and (jour["statut"] == "En attente").sum() == 3 == len(recus)      # notification : misés seulement
    s = jour[jour["statut"] == "Suivi"]
    assert set(s["note"]) == {ui.NOTE_PLAFOND} and s["cote"].notna().all() and s["lu_bet365"].notna().all()
    bk2, recus2 = _robot(monkeypatch, bk, n)                          # passage suivant : rien de plus
    assert len(bk2) == len(bk) and recus2 == []


def test_les_suivis_au_dessus_ne_comptent_pas_dans_la_bankroll(monkeypatch):
    bk, _ = _robot(monkeypatch, VIDE, [pari(i) for i in range(6)])
    bk.loc[bk["note"] == ui.NOTE_PLAFOND, ["statut", "gain"]] = ["Suivi · Perdu", -30.0]
    assert ui.base_plafond(bk, "2026-12-24") == 1000.0
