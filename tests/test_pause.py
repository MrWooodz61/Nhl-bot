"""22 déc. : pause des nouveaux paris (interrupteur ui.PAUSE_MISES)."""
import ast
import base64
import io
import pathlib
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd

import parallele
import ui

RACINE = pathlib.Path(__file__).resolve().parent.parent
TOP = pd.DataFrame([{"Match": "A @ B", "Sélection": "X", "Edge": .05}])


def test_interrupteur(monkeypatch):
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    assert len(ui.appliquer_pause(TOP)) == 0 and list(ui.appliquer_pause(TOP).columns) == list(TOP.columns)
    assert ui.appliquer_pause(None) is None and ui.appliquer_pause(pd.DataFrame()).empty
    monkeypatch.setattr(ui, "PAUSE_MISES", False)
    assert ui.appliquer_pause(TOP) is TOP


def test_les_trois_moteurs_passent_par_la_pause():
    for f in ("app.py", "equipes.py", "ufc.py"):
        assert RACINE.joinpath(f).read_text(encoding="utf-8").count("ui.appliquer_pause(top, ") == 1


def test_un_pari_deja_pris_reste_intact(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: None)
    bk = pd.DataFrame([{"date": "2026-12-22", "match": "BUF @ PIT", "selection": "Bryan Rust plus de 0.5", "cote": -127.0,
                        "mise": 10.0, "statut": "En attente", "gain": 0.0, "modele": ui.MODELE, "cote_matin": -127.0,
                        "cote_finale": -127.0, "note": ""}])
    apres, _ = ui.remplacer_picks(bk, [], lambda r: True, maintien={("BUF @ PIT", "Bryan Rust plus de 0.5"): -127})
    assert len(apres) == 1 and apres.iloc[0][["cote", "mise", "statut"]].tolist() == [-127.0, 10.0, "En attente"]


VIEUX = pd.DataFrame([
    {"date": "2026-12-22", "match": "BUF @ PIT", "selection": "Bryan Rust plus de 0.5", "cote": -127.0, "mise": 10.0, "statut": "En attente", "gain": 0.0},
    {"date": "2026-12-21", "match": "A @ B", "selection": "A", "cote": 120.0, "mise": 5.0, "statut": "Gagné", "gain": 6.0},
    {"date": "2026-12-22", "match": "C @ D", "selection": "C", "cote": 110.0, "mise": 10.0, "statut": "Suivi", "gain": 0.0}])
NEUF = {"date": "2026-12-22", "match": "E @ F", "selection": "E", "cote": 130.0, "mise": 10.0, "gain": 0.0}


def _ecrire(depot, monkeypatch, lecture_ratee=False):
    """La VRAIE fonction _gh_ecrire de app.py, avec un faux GitHub."""
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    ratees = {}
    def lire(f):
        if lecture_ratee:
            ratees[f] = True
            return pd.DataFrame(), None
        return (pd.read_csv(io.StringIO(depot[f])) if f in depot else pd.DataFrame()), "sha"
    def put(url, headers=None, json=None, timeout=None):
        depot[url.split("/contents/")[1]] = base64.b64decode(json["content"]).decode()
        return SimpleNamespace(status_code=200, text="")
    ns = {"pd": pd, "ui": ui, "base64": base64, "datetime": datetime, "TZ": ZoneInfo("America/Toronto"), "BRANCHE": "donnees",
          "_gh": lambda: ({"a": 1}, "x/y"), "gh_lire": lire, "_lectures_ratees": lambda: ratees, "_branche_prete": lambda: True,
          "requests": SimpleNamespace(put=put)}
    for n in ast.parse(RACINE.joinpath("app.py").read_text(encoding="utf-8")).body:
        if isinstance(n, ast.FunctionDef) and n.name == "_gh_ecrire":
            exec(compile(ast.Module([n], []), "app", "exec"), ns)
    return ns["_gh_ecrire"]


def test_ecriture_directe_d_un_nouveau_pari_bloquee(monkeypatch):
    """Même si un autre morceau de code essaie d'enregistrer un pari sans passer par la sélection."""
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    for f in ui.FICHIERS_BANKROLL:
        for statut in ("En attente", "Gagné", "Perdu", "Remboursé", "autre"):
            depot = {f: VIEUX.to_csv(index=False)}
            _ecrire(depot, monkeypatch)(f, pd.concat([VIEUX, pd.DataFrame([{**NEUF, "statut": statut}])], ignore_index=True), "sha")
            assert depot[f] == VIEUX.to_csv(index=False)             # fichier identique, octet pour octet
    depot = {}
    _ecrire(depot, monkeypatch)("bankroll_ufc.csv", pd.DataFrame([{**NEUF, "statut": "En attente"}]), None)
    assert len(depot["bankroll_ufc.csv"].splitlines()) == 1          # nouveau fichier : l'en-tête seulement


def test_reglement_suivis_et_cloture_permis(monkeypatch):
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    depot = {"bankroll_lnh.csv": VIEUX.to_csv(index=False)}
    n = VIEUX.assign(p_fermeture=[.6, None, None]); n.loc[0, ["statut", "gain"]] = ["Gagné", 7.87]; n.loc[2, "statut"] = "Suivi · Perdu"
    n = pd.concat([n, pd.DataFrame([{**NEUF, "statut": "Suivi"}])], ignore_index=True)
    assert _ecrire(depot, monkeypatch)("bankroll_lnh.csv", n, "sha")
    assert depot["bankroll_lnh.csv"] == n.to_csv(index=False)


def test_un_suivi_ne_peut_pas_devenir_un_pari(monkeypatch):
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    n = VIEUX.copy(); n.loc[2, "statut"] = "En attente"
    assert (ui.sans_nouveaux_paris(VIEUX, n)["match"] == "C @ D").sum() == 0


def test_double_d_un_pari_existant_bloque():
    n = pd.concat([VIEUX, VIEUX.iloc[[0]].assign(cote=-110.0)], ignore_index=True)
    assert len(ui.sans_nouveaux_paris(VIEUX, n)) == len(VIEUX)


def test_lecture_ratee_aucune_ecriture(monkeypatch):
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    depot = {"bankroll_lnh.csv": VIEUX.to_csv(index=False)}
    assert not _ecrire(depot, monkeypatch, lecture_ratee=True)("bankroll_lnh.csv", VIEUX.iloc[:1], "sha")
    assert depot["bankroll_lnh.csv"] == VIEUX.to_csv(index=False)


def test_ni_ajout_ni_notification(monkeypatch):
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: None)
    monkeypatch.setattr(ui, "notifier", lambda *a: (_ for _ in ()).throw(AssertionError("notification envoyée")))
    bk, change = ui.remplacer_picks(VIEUX.assign(modele=ui.MODELE), [{**NEUF, "statut": "En attente"}], lambda r: True)
    assert len(bk) == len(VIEUX) and "E @ F" not in set(bk["match"])


def test_journal_des_refus_sans_limite(monkeypatch):
    monkeypatch.setattr(ui, "PAUSE_MISES", True)
    F = {}
    lire, ecrire = (lambda f: (F.get(f, pd.DataFrame()), "s")), (lambda f, d, s: F.__setitem__(f, d) or True)
    top = pd.DataFrame([{"Match": f"M{i}", "Sélection": "X", "Marché": "Prop", "Cote": 120, "Book": "bet365", "p_marche": .5,
                         "p_bot": .5, "Edge": .04} for i in range(12)])
    for h in (17, 20):
        assert ui.appliquer_pause(top, "NBA").empty
        assert ui.noter_refus("NBA", lire, ecrire, datetime(2026, 12, 22, h, 4, 9))
    d = F["refus_pause_2026-12-22.csv"]
    assert len(d) == 24 and d["passage"].nunique() == 2 and set(d["raison"]) == {"pause"}
    assert not ui.noter_refus("NBA", lire, ecrire, datetime(2026, 12, 22, 23))          # rien de neuf : rien noté


def test_une_seule_porte_d_ecriture_vers_github():
    """Si quelqu'un ajoute une autre façon d'écrire dans GitHub, ce test échoue."""
    for p in RACINE.glob("*.py"):
        n = p.read_text(encoding="utf-8").count("requests.put(")
        assert n == (3 if p.name == "app.py" else 0), p.name          # 2 dans _gh_ecrire, 1 pour etat_app.txt
