"""23 déc. : l'onglet NBA prenait plus de 3 minutes avec 15 matchs. Mêmes résultats, sans refiltrer pandas à chaque ligne."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import oddspapi, ui


def test_ligne_principale_vite_et_juste():
    R = []
    for b in range(80):
        R += [("h2h", "D", None, -110, b), ("h2h", "V", None, -110, b)]
        for l in range(60):
            ec = abs(l - 20) * 9
            if l != 20 and b % 3 == 0:
                continue
            R += [("spreads", "D", l - .5, -110 - ec, b), ("spreads", "V", .5 - l, 100 + ec, b),
                  ("totals", "Plus", 200.5 + l, -110 - ec, b), ("totals", "Moins", 200.5 + l, 100 + ec, b)]
    g = pd.DataFrame(R, columns=["marche", "sel", "point", "cote", "book"])
    g["book"] = "s" + g["book"].astype(str)
    t = time.time()
    r = ui.ligne_principale(g[g.marche != "h2h"], "D")
    assert r == {"spreads": 19.5, "totals": 220.5} and time.time() - t < 1.5


def test_prop_vite():
    j = oddspapi._aujourdhui()
    lignes = [{"type": t, "periode": "result", "ligne": k + .5, "prop": True, "issue": i, "joueur": f"Nom{n}, Prenom{n}",
               "prix": 1.9, "principale": False} for n in range(20) for k in range(20) for i in ("Over", "Under")
              for t in ("playertotals-points", "playertotals-rebounds", "playertotals-steals", "playertotals-blocks")]
    lst = [{"noms": ("Miami Heat", "Chicago Bulls"), "prix": {}, "jour": j, "lignes": lignes}]
    t = time.time()
    for k in range(400):
        assert oddspapi.cote_prop(lst, "Miami Heat", "Chicago Bulls", f"Prenom{k % 20} Nom{k % 20}", "player_rebounds", bool(k % 2), 19.5) == -111
    assert time.time() - t < 2.5
