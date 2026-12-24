"""24 déc. : ligne « 📊 Passé x de ses 10 derniers matchs » (affichage seulement)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import fiches, formes, memoire, nhl_props


def _feuilles(vals, col="PTS", eq="NYK"):
    return pd.DataFrame([{"match_id": str(100 + i), "equipe": eq, "joueur": "Jalen Brunson", "MIN": 30, col: v} for i, v in enumerate(vals)])


def _r(sel, stat="player_points", match="NYK @ BOS", **k):
    return pd.Series({"match": match, "selection": sel, "joueur": "Jalen Brunson", "stat": stat, **k})


def test_texte(monkeypatch):
    f = fiches.calculer("NBA", _feuilles([10] * 15 + [30] * 10))
    monkeypatch.setattr(fiches, "_fiches", lambda sp: f)
    assert formes.texte("NBA", _r("Jalen Brunson · plus de 20.5 points")) == "📊 Passé 10 de ses 10 derniers matchs · 10 de ses 20 derniers"
    assert formes.texte("NBA", _r("Jalen Brunson · moins de 20.5 points")) == "📊 Passé 0 de ses 10 derniers matchs · 10 de ses 20 derniers"
    assert formes.texte("NBA", _r("Jalen Brunson · plus de 20.5 points", match="LAL @ BOS")) == ""       # pas son équipe
    assert formes.texte("NBA", _r("Plus de 220.5", stat=None)) == "" == formes.texte("UFC", _r("x")) == formes.texte(None, _r("x"))
    f2 = fiches.calculer("NBA", _feuilles([30] * 7))
    monkeypatch.setattr(fiches, "_fiches", lambda sp: f2)
    assert formes.texte("NBA", _r("Jalen Brunson · plus de 20.5 points")) == "📊 Passé 7 de ses 7 derniers matchs"
    f3 = fiches.calculer("NBA", _feuilles([30] * 4))
    monkeypatch.setattr(fiches, "_fiches", lambda sp: f3)
    assert formes.texte("NBA", _r("Jalen Brunson · plus de 20.5 points")) == ""                            # trop peu de matchs


def test_paris_lus():
    assert formes.pari(_r("X · marque un touché", "player_anytime_td")) == ("player_anytime_td", 0.5, True)
    assert formes.pari(_r("X · ne marque pas de touché", "player_anytime_td")) == ("player_anytime_td", 0.5, False)
    assert formes.pari(pd.Series({"Sélection": "Nick Suzuki plus de 0.5 passes", "Marché": "assists"})) == ("assists", 0.5, True)


def test_lnh(monkeypatch):
    class N:
        def roster(self, t): return {"forwards": [{"id": 5, "firstName": {"default": "Nick"}, "lastName": {"default": "Suzuki"}}]} if t == "MTL" else {}
        def game_log(self, i, s): return [{"gameDate": f"2026-11-{30 - k:02d}", "goals": 0, "assists": int(k < 6), "shots": 2, "teamAbbrev": "MTL"} for k in range(12)]
    monkeypatch.setattr(nhl_props, "NHL", N)
    r = pd.Series({"Match": "TOR @ MTL", "Sélection": "Nick Suzuki plus de 0.5 passes", "Marché": "assists", "joueur": "Nick Suzuki"})
    assert formes.texte("LNH", r) == "📊 Passé 6 de ses 10 derniers matchs · 6 de ses 12 derniers"
    monkeypatch.setattr(nhl_props, "NHL", lambda: 1 / 0)
    assert formes.texte("LNH", r) == ""


def test_completer(monkeypatch):
    vus = {}
    monkeypatch.setattr(memoire, "feuilles", lambda ids, f, lire, par, max_nouvelles: vus.update(ids=ids, f=f, n=max_nouvelles))
    s = pd.DataFrame({"id": range(30), "dom": ["NYK"] * 30, "vis": ["BOS"] * 30})
    formes.completer("NBA", {"NYK"}, s, __import__("nba_props"), None, None)
    assert vus["ids"] == list(range(10, 30)) and vus["f"] == "cache_joueurs_nba.csv" and vus["n"] == 24
