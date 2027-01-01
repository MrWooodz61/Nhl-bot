"""1er janv. 2027 : rapport officiel de la NBA, joueurs incertains et raisons de chaque pick."""
import os
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd

import raisons as R
import simple
import ui

J, TZ = date(2027, 1, 1), ZoneInfo("America/Toronto")
TXT = ("Injury Report: 01/01/27 02:15 PM 01/01/2027 07:30 (ET) ORL@DET Orlando Magic Banchero, Paolo Out Injury Carter Jr., Wendell Questionable "
       "Detroit Pistons NOT YET SUBMITTED LAC@TOR LA Clippers Garland, Darius Available 01/02/2027 Bane, Desmond Out")
EQ = {"ORL": "Orlando Magic", "DET": "Detroit Pistons", "LAC": "LA Clippers", "TOR": "Toronto Raptors"}
NOMS = ["Paolo Banchero", "Wendell Carter Jr.", "Desmond Bane", "Darius Garland", "Jalen Duren"]
DE = {"desmond bane": "ORL", "jalen duren": "DET"}


def _bl(*l):
    return pd.DataFrame([dict(joueur=a, statut=b, blessure=c) for a, b, c in l])


def test_rapport_du_bon_jour_et_noms_avec_jr():
    assert R.lire(TXT, NOMS, J) == {"paolo banchero": "out", "wendell carter": "questionable", "darius garland": "available"}      # Bane : demain seulement
    assert R.equipes_remises(TXT, EQ, J) == {"ORL", "LAC"}


def test_le_rapport_passe_avant_espn():
    bl = _bl(("Desmond Bane", "Day-To-Day", "Ankle"), ("Jalen Duren", "Day-To-Day", "Knee"), ("Darius Garland", "Out", "Rest"), ("Paolo Banchero", "Day-To-Day", "Ankle"))
    s = {k: v["statut"] for k, v in R.statuts(bl, TXT, "14:15", NOMS, EQ, DE, J).items()}
    # Bane : son équipe a remis sa liste sans lui, il joue. Duren : équipe pas remise, ESPN compte. Garland : le rapport dit disponible.
    assert s == {"paolo banchero": "absent", "wendell carter": "incertain", "jalen duren": "incertain"}


def test_sans_rapport_on_garde_espn():
    s = R.statuts(_bl(("Desmond Bane", "Out", "Ankle"), ("Jalen Duren", "Questionable", "Thumb")), "", "", NOMS, EQ, DE, J)
    assert s["desmond bane"]["statut"] == "absent" and s["jalen duren"] == {"nom": "Jalen Duren", "statut": "incertain", "raison": "pouce", "source": "ESPN"}


def test_pdf_absent_ou_casse():
    class Rep:
        status_code, content = 403, b""
    t = datetime(2027, 1, 1, 14, 7, tzinfo=TZ)
    vus = []
    assert R.telecharger(t, lambda u: vus.append(u) or Rep()) == ("", "") and "02_00PM" in vus[0] and len(vus) == 6
    Rep.status_code, Rep.content = 200, b"%PDF casse"
    assert R.telecharger(t, lambda u: Rep()) == ("", "")


def _donnees():
    s = pd.DataFrame({"id": [str(i) for i in range(20)], "debut": pd.date_range("2026-12-13 00:30", periods=20, freq="D", tz="UTC")})     # dernier : 31 déc. au soir
    f = pd.DataFrame([dict(match_id=str(i), equipe="ORL", joueur=j, MIN=m if i < 15 else m2, PTS=p, REB=i % 10, AST=2, **{"3PT": 1})
                      for i in range(20) for j, m, m2, p in (("Nikola Vučević", 18, 26, 9), ("Paolo Banchero", 35, 35, 25), ("Petit Role", 8, 8, 2))])
    return f, s


def test_raisons_d_un_pari():
    p = R.profils(*_donnees())
    st = {"paolo banchero": {"nom": "Paolo Banchero", "statut": "absent", "raison": "", "source": ""}, "petit role": {"nom": "Petit Role", "statut": "absent", "raison": "", "source": ""}}
    r = R.raisons("Nikola Vucevic", "player_rebounds", 7.5, J, p, st)
    assert r == {"moyenne": 4.5, "sous": 16, "sur": 4, "n": 20, "min5": 26.0, "min_avant": 18.0, "hier": 1, "absents": "Paolo Banchero"}
    l = " | ".join(R.phrases(dict(r, p_pinnacle=.571), .571, 1.8, selection="Nikola Vucevic · moins de 7.5 rebonds"))
    assert "Pinnacle lui donne 57 %" in l and "Cote juste 1,75, bet365 paye 1,80" in l and "sous la ligne dans 16 matchs sur 20" in l and "26 minutes" in l
    assert R.raisons("Inconnu", "player_points", 9.5, J, p, st) == {}                     # rien d'inventé


def test_cote_trop_basse_selon_pinnacle():
    """Risacher, 1er janv. : 55 % selon l'ancienne méthode, 50 % selon Pinnacle."""
    l = R.phrases({"p_pinnacle": .5}, .5473, 1.9, selection="Zaccharie Risacher · moins de 1.5 tirs de 3")
    assert "50 %" in l[0] and "Cote juste 2" in l[0] and "trop basse" in l[1]


def test_le_moment_du_choix_ne_change_pas():
    a = pd.DataFrame([dict(date="2027-01-01", match="A @ B", selection="x", p_pinnacle=.6, statut="incertain", note_le="2027-01-01 14:02")], columns=R.COLS)
    meme, ch = R.fusionner(a, a)
    assert not ch and len(meme) == 1
    b, ch = R.fusionner(a, a.assign(p_pinnacle=.5, statut=None, note_le="2027-01-01 17:02"))
    assert ch and len(b) == 1 and b.at[0, "p_pinnacle"] == .6 and b.at[0, "statut"] == "incertain" and b.at[0, "statut_maj"] == "joue"
    assert "Confirmé, il joue (à 17:02)" in " ".join(R.phrases(b.iloc[0].to_dict(), .6, 1.8))
    assert not R.fusionner(b, a.assign(statut=None, note_le="2027-01-01 20:02"))[1]


def test_incertain_suivi_a_part():
    d = dict(date="2027-01-01", date_espn="20270101", match="A @ B", marche="Prop", selection="Alex Sarr · moins de 1.5 tirs de 3", cote=-111, p_bot=.55, methode="pinnacle")
    import parallele
    vrai = parallele.lecture_seule, parallele.cotes_vieilles
    parallele.lecture_seule = parallele.cotes_vieilles = lambda: False
    try:
        bk, ch = ui.ajouter_suivis(pd.DataFrame(columns=["match", "selection", "statut"]), [], lambda r: True, incertains=[d])
    finally:
        parallele.lecture_seule, parallele.cotes_vieilles = vrai
    r = bk.iloc[0].to_dict()
    assert ch and r["statut"] == "Suivi" and r["note"] == ui.NOTE_INCERTAIN and simple.section(r) == simple.INCERTAINS
    f = simple.bilan_sections({"NBA": bk.assign(statut="Suivi · Perdu")})
    assert (simple.AUTRES, "NBA") not in f and (simple.BOT, "NBA") not in f               # ne touche pas la fiche des autres sections
    assert ui.bilan_methodes({"NBA": bk}, {}, pd.DataFrame()) == []


def test_ecriture_robot_seulement(monkeypatch):
    import parallele
    e = []
    t = pd.DataFrame([dict(date="2027-01-01", match="A @ B", selection="x")], columns=R.COLS)
    monkeypatch.setattr(parallele, "est_robot", lambda: False)
    R.noter(lambda f: (pd.DataFrame(), None), lambda *a: e.append(a[0]), t)
    assert not e
    monkeypatch.setattr(parallele, "est_robot", lambda: True)
    R.noter(lambda f: (pd.DataFrame(), None), lambda *a: e.append(a[0]), t)
    assert e == ["raisons_nba.csv"]
