"""21 déc. : les deux côtés d'un écart doivent être regroupés par le handicap du DOMICILE, pas par |ligne|."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui


def _gm():
    r = lambda sel, pt, c, b="dk", m="spreads": dict(marche=m, sel=sel, point=pt, cote=c, book=b)
    return pd.DataFrame([
        r("FLA", -1.5, 106), r("STL", 1.5, -138),            # vraie puck line : FLA −1,5 / STL +1,5
        r("FLA", -1.5, 105, "fd"), r("STL", 1.5, -140, "fd"),
        r("STL", -1.5, 350),                                  # ligne alternative STL −1,5 (sans son vrai côté FLA +1,5)
        r("FLA", 1.5, -400, "mgm"), r("STL", -1.5, 330, "mgm"),   # l'alternative complète chez un 3e site
        r("Plus", 6.5, -126, m="totals"), r("Moins", 6.5, 104, m="totals")])


def test_cle_ecart_domicile():
    k = ui.cle_ligne(_gm(), "FLA")
    g = _gm().assign(k=k)
    # FLA −1,5 et STL +1,5 ont la même clé (−1,5) ; STL −1,5 a la clé +1,5
    assert set(g[(g.marche == "spreads") & (g.k == -1.5)].sel) == {"FLA", "STL"}
    assert set(g[(g.marche == "spreads") & (g.k == -1.5)].point) == {-1.5, 1.5}
    assert set(g[(g.marche == "spreads") & (g.k == 1.5)].point) == {-1.5, 1.5}     # l'alternative, à part
    assert (g[g.marche == "totals"].k == 6.5).all()


def test_principale_bon_marche():
    p = ui.ligne_principale(_gm(), "FLA")
    assert p["spreads"] == -1.5 and p["totals"] == 6.5      # FLA −1,5 (2 sites des deux côtés) et pas l'alternative


def test_ancien_bug_aurait_melange():
    # sans le domicile (ancien comportement), FLA −1,5 et STL −1,5 se retrouvent dans le même groupe
    g = _gm().assign(k=ui.cle_ligne(_gm()))
    assert {("FLA", -1.5), ("STL", -1.5)} <= set(zip(g[(g.marche == "spreads") & (g.k == 1.5)].sel,
                                                       g[(g.marche == "spreads") & (g.k == 1.5)].point))
