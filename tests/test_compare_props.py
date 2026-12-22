import io
import pandas as pd
import compare_props as cp
import nhl_props as nhl


def _rows():
    b = {"market": "player_points", "player": "Nick Suzuki"}
    return [{**b, "book": "FanDuel", "line": 0.5, "over": -140, "under": 110},
            {**b, "book": "bet365", "line": 0.5, "over": -120, "under": -110},
            {**b, "book": "PrizePicks", "line": 0.5, "over": -119, "under": -119},
            {**b, "book": "FanDuel", "line": 1.5, "over": 200, "under": -260}]


def test_le_site_choisi_ne_change_pas():
    (c,) = nhl.best_line(_rows())
    assert (c["book"], c["line"], c["over"], c["under"]) == ("bet365", 0.5, -120, -110)
    assert [s["book"] for s in c["sites"]] == ["FanDuel", "bet365"]      # même ligne, sans site fantasy


def test_moyenne_et_autres_sites():
    r = cp.comparer(nhl.best_line(_rows())[0]["sites"], "bet365")
    fd, b365 = cp.proba_site(-140, 110), cp.proba_site(-120, -110)
    assert r["n_sites"] == 2 and r["p_moyenne"] == round((fd + b365) / 2, 4) and r["p_autres"] == round(fd, 4)
    assert cp.comparer([{"book": "bet365", "over": 150, "under": None}], "bet365")["p_autres"] is None
    assert abs(cp.proba_site(150, None) - 0.4 / 1.08) < 1e-9


def _cand(match, cote=-120):
    return pd.DataFrame([{"type": "prop", "Match": match, "joueur": "A", "Marché": "player_points", "point": 0.5,
                          "Book": "bet365 (cote typique)", "Cote": cote, "p_marche": 0.51, "p_un_site": 0.51, "p_hist": 0.6,
                          "site_ref": "dk", "sites": [{"book": "dk", "over": cote, "under": -110},
                                                      {"book": "fd", "over": 100, "under": -120}]},
                         {"type": "équipe", "Match": match, "Book": "x", "Cote": 100, "p_marche": .5}])


def test_noter_garde_la_derniere_valeur_avant_match(monkeypatch):
    import parallele
    stock, ecrits = {}, []
    lire = lambda f: (pd.read_csv(io.StringIO(stock[f])) if f in stock else pd.DataFrame(), "s")
    def ecrire(f, df, sha):
        stock[f] = df.to_csv(index=False); ecrits.append(f); return True
    monkeypatch.setattr(parallele, "lecture_seule", lambda: True)
    assert cp.noter(_cand("A @ B"), "2026-12-22", lire, ecrire) is False
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    assert cp.noter(_cand("A @ B"), "2026-12-22", lire, ecrire)
    assert not cp.noter(_cand("A @ B"), "2026-12-22", lire, ecrire)      # rien de nouveau
    assert cp.noter(_cand("C @ D", 105), "2026-12-22", lire, ecrire)     # A @ B commencé : sa ligne reste
    d = pd.read_csv(io.StringIO(stock["compare_props_lnh_2026-12-22.csv"]))
    # la cote bet365 est estimée : c'est le site de référence (dk) qu'on enlève des « autres »
    assert (d["p_autres"] == round(cp.proba_site(100, -120), 4)).all() and (d["site_ref"] == "dk").all()
    assert list(d["match"]) == ["A @ B", "C @ D"] and len(ecrits) == 2


def test_faux_sites_et_betrivers():
    assert not any(cp.vrai_site(b) for b in ("PrizePicks", "DraftKings Pick6", "ParlayPlay", "Betr", "ReBet", "Dabble"))
    assert all(cp.vrai_site(b) for b in ("BetRivers", "DraftKings", "Bet99", "Pinnacle", "BetMGM", "bet365"))


def test_copies_un_seul_vote_et_prix_aberrant_ignore():
    s = lambda b, o, u: {"book": b, "over": o, "under": u}
    kambi = [s(b, -182, 130) for b in ("Bally Bet", "Unibet", "betPARX")]
    r = cp.comparer(kambi + [s("DraftKings", -150, 120)], "Bally Bet")
    assert r["n_sites"] == 2
    assert r["p_moyenne"] == round((cp.proba_site(-182, 130) + cp.proba_site(-150, 120)) / 2, 4)
    r2 = cp.comparer([s("DraftKings", -150, 120), s("Pinnacle", -152, 125), s("ProphetX", 900, -2000)], "DraftKings")
    assert r2["n_sites"] == 2 and r2["p_moyenne"] > 0.55
    assert cp.comparer(kambi, "Unibet") | {"p_moyenne": 0} == {"p_moyenne": 0, "p_autres": None, "n_sites": 1}


def test_site_fantasy_jamais_choisi():
    rows = [{"market": "m", "player": "A", "book": "ParlayPlay", "line": 1.5, "over": -110, "under": -110},
            {"market": "m", "player": "A", "book": "Dabble", "line": 1.5, "over": -110, "under": -110},
            {"market": "m", "player": "A", "book": "Pinnacle", "line": 0.5, "over": -120, "under": 100}]
    (c,) = nhl.best_line(rows)
    assert (c["book"], c["line"]) == ("Pinnacle", 0.5)
