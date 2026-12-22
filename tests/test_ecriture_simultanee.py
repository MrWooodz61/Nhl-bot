"""22 déc. : deux passages du robot qui écrivent en même temps ne s'écrasent plus."""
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

APP = pathlib.Path(__file__).resolve().parent.parent.joinpath("app.py").read_text(encoding="utf-8")
L = lambda m, statut="En attente", gain=0.0, **k: {"date": "2026-12-23", "match": m, "selection": "X", "cote": 120, "mise": 10.0,
                                                   "statut": statut, "gain": gain, **k}
BASE = pd.DataFrame([L("A @ B"), L("C @ D"), L("E @ F", "Suivi")])


class FauxGitHub:
    """Refuse (409) un sha périmé, comme le vrai."""
    def __init__(self, df):
        self.texte, self.n = df.to_csv(index=False), 1

    def get(self, url, **k):
        j = {"sha": f"s{self.n}", "content": base64.b64encode(self.texte.encode()).decode(), "encoding": "base64", "size": 10}
        return SimpleNamespace(status_code=200, json=lambda: j, text="", raise_for_status=lambda: None)

    def put(self, url, json=None, **k):
        if json.get("sha") != f"s{self.n}":
            return SimpleNamespace(status_code=409, text="sha")
        self.texte, self.n = base64.b64decode(json["content"]).decode(), self.n + 1
        return SimpleNamespace(status_code=200, text="")


def _app(gh, monkeypatch):
    """Les VRAIES fonctions gh_lire et _gh_ecrire de app.py."""
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(ui, "PAUSE_MISES", False)
    ratees = {}
    ns = {"pd": pd, "ui": ui, "base64": base64, "io": io, "datetime": datetime, "TZ": ZoneInfo("America/Toronto"), "BRANCHE": "donnees",
          "_gh": lambda: ({"a": 1}, "x/y"), "_lectures_ratees": lambda: ratees, "_branche_prete": lambda: True, "requests": gh, "_BASES": {}}
    for n in ast.parse(APP).body:
        if isinstance(n, ast.FunctionDef) and n.name in ("_retenir_base", "_csv_de", "gh_lire", "_gh_ecrire"):
            exec(compile(ast.Module([n], []), "app", "exec"), ns)
    return ns


def test_deux_passages_aucun_pari_perdu(monkeypatch):
    gh = FauxGitHub(BASE); ns = _app(gh, monkeypatch); f = "bankroll_lnh.csv"
    a, sa = ns["gh_lire"](f); b, sb = ns["gh_lire"](f)                    # les deux lisent la même version
    a = pd.concat([a, pd.DataFrame([L("G @ H")])], ignore_index=True); a.loc[0, ["statut", "gain"]] = ["Gagné", 12.0]
    b = pd.concat([b, pd.DataFrame([L("I @ J", lu_bet365="18:25")])], ignore_index=True); b.loc[1, ["statut", "gain"]] = ["Perdu", -10.0]
    assert ns["_gh_ecrire"](f, a, sa) and ns["_gh_ecrire"](f, b, sb)
    d = pd.read_csv(io.StringIO(gh.texte)).set_index("match")
    assert list(d.index) == ["A @ B", "C @ D", "E @ F", "G @ H", "I @ J"]
    assert d["statut"].tolist() == ["Gagné", "Perdu", "Suivi", "En attente", "En attente"] and d.loc["I @ J", "lu_bet365"] == "18:25"


def test_le_meme_pari_pris_deux_fois_reste_unique():
    n = pd.concat([BASE, pd.DataFrame([L("G @ H")])], ignore_index=True)
    assert len(ui.fusionner(BASE, n, n.copy())) == 4


def test_un_resultat_regle_n_est_jamais_rouvert():
    autre = BASE.copy(); autre.loc[0, ["statut", "gain"]] = ["Gagné", 12.0]
    nous = BASE.copy(); nous["p_fermeture"] = [.6, .5, .5]
    assert ui.fusionner(BASE, autre, nous).iloc[0]["statut"] == "Gagné"
    assert ui.fusionner(BASE, nous, autre).iloc[0]["statut"] == "Gagné"


def test_sans_base_connue_rien_n_est_ecrit(monkeypatch):
    gh = FauxGitHub(BASE); ns = _app(gh, monkeypatch); avant = gh.texte
    assert not ns["_gh_ecrire"]("bankroll_nba.csv", BASE.iloc[:1], "vieux") and gh.texte == avant


def test_sans_conflit_ecriture_normale(monkeypatch):
    gh = FauxGitHub(BASE); ns = _app(gh, monkeypatch); d, s = ns["gh_lire"]("bankroll_nfl.csv")
    d.loc[0, "statut"] = "Perdu"
    assert ns["_gh_ecrire"]("bankroll_nfl.csv", d, s) and gh.texte == d.to_csv(index=False)
