"""27 déc. : le tableau des méthodes côte à côte (affichage seulement)."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1]))
import ui

C = ["date", "match", "selection", "cote", "statut", "methode", "p_marche", "p_bot", "mise"]
B = pd.DataFrame([
    ["2026-12-26", "A @ B", "x", 100, "Gagné", "pinnacle", 0.52, 0.53, 10],            # les autres sites confirment
    ["2026-12-26", "A @ B", "y", 100, "Perdu", "les deux", 0.48, 0.53, 10],            # ils ne confirment pas
    ["2026-12-26", "A @ B", "z", 100, "Perdu", "pinnacle", 0.53, 0.53, 10],            # aucun autre site
    ["2026-12-26", "A @ B", "s", 150, "Suivi · Gagné", "pinnacle", 0.41, 0.42, 0],
    ["2026-12-26", "A @ B", "o", -110, "Suivi · Perdu", "ancienne", 0.5, 0.55, 0],
    ["2026-12-26", "A @ B", "r", 100, "Retiré", "pinnacle", 0.52, 0.53, 10],
    ["2026-12-26", "A @ B", "m", 100, "Remboursé", "pinnacle", 0.52, 0.53, 10],
    ["2026-12-22", "A @ B", "v", 100, "Gagné", None, 0.52, 0.53, 10],                  # avant les méthodes
], columns=C)
L = pd.DataFrame([["chances", "2026-12-26", "A @ B", "c", -400, "Gagné"], ["prix", "2026-12-26", "A @ B", "x", 100, "Gagné"]],
                 columns=["liste", "date", "match", "selection", "cote", "statut"])
CLO = pd.DataFrame([["NBA", "2026-12-26", "A @ B", "x", 0.55], ["NBA", "2026-12-26", "A @ B", "z", None]], columns=["sport", "date", "match", "selection", "p_pinnacle"])


def test_chaque_methode_a_ses_paris():
    r = {x["methode"].split(" ", 1)[1]: x for x in ui.bilan_methodes({"NBA": B}, {"NBA": L}, CLO)}
    f = {k: (x["gagnes"], x["perdus"], round(x["profit"], 2), x["n"]) for k, x in r.items()}
    assert f == {"Paris du bot": (1, 2, -10.0, 1), "Double accord": (1, 0, 10.0, 1), "Proches des règles": (1, 0, 15.0, 0),
                 "Ancienne méthode": (0, 1, -10.0, 0), "Bonnes chances": (1, 0, 2.5, 0), "Meilleur prix": (1, 0, 10.0, 1)}
    assert abs(r["Double accord"]["avantage"] - 0.10) < 1e-9 and r["Ancienne méthode"]["avantage"] is None


def test_sans_donnees():
    v = pd.DataFrame()
    assert ui.bilan_methodes({}, {}, v) == [] and ui.bilan_methodes({"NBA": v}, {"NBA": None}, None) == []
    assert ui.bilan_methodes({"NBA": B}, {}, v)[0]["avantage"] is None
