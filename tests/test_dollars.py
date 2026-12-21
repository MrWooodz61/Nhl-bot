"""Bilan en dollars : misé, retour, profit, en attente, bankroll par sport."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui


def _tout():
    return pd.DataFrame([
        dict(date="2026-12-21", match="CBJ @ PHI", selection="Del Bel Belluz plus de 0.5", cote=150, mise=10.0, statut="Gagné", gain=15.0, sport="🏒 LNH"),
        dict(date="2026-12-21", match="CBJ @ PHI", selection="Dvorak plus de 0.5", cote=135, mise=5.0, statut="Perdu", gain=-5.0, sport="🏒 LNH"),
        dict(date="2026-12-20", match="NE @ KC", selection="Hockenson plus de 4.5", cote=170, mise=5.0, statut="Remboursé", gain=0.0, sport="🏈 NFL"),
        dict(date="2026-12-21", match="PHX @ MIN", selection="Gobert moins de 11.5", cote=-112, mise=20.0, statut="En attente", gain=0.0, sport="🏀 NBA"),
        dict(date="2026-12-21", match="A @ B", selection="X", cote=100, mise=10.0, statut="Suivi · Gagné", gain=10.0, sport="🏀 NBA"),
        dict(date="2026-12-21", match="A @ B", selection="Y", cote=100, mise=10.0, statut="Retiré", gain=0.0, sport="🏀 NBA"),
    ])


def test_tableau_et_totaux():
    df, tot = ui.tableau_dollars(_tout(), "2026-12-21")
    assert len(df) == 4                                    # suivis et retirés exclus
    g = df[df["Résultat"] == "✅ Gagné"].iloc[0]
    assert g["Retour"] == 25.0 and g["Profit"] == 15.0 and g["Cote"] == "2,50"
    assert df[df["Résultat"] == "❌ Perdu"].iloc[0]["Retour"] == 0.0
    assert df[df["Résultat"] == "↩️ Remboursé"].iloc[0]["Retour"] == 5.0
    a = df[df["Résultat"] == "⏳ En attente"].iloc[0]
    assert a["Profit"] is None or a["Profit"] != a["Profit"]
    assert abs(a["Si ça passe"] - 20 * (1 + 100 / 112)) < 0.01
    assert tot["mise"] == 20.0 and tot["retour"] == 30.0 and tot["profit"] == 10.0 and tot["n_att"] == 1


def test_bankroll_par_sport():
    df, _ = ui.tableau_dollars(_tout(), "2026-12-21")
    br = dict((s, v) for s, v, _ in ui.bankrolls(df, ["🏒 LNH", "🏈 NFL", "🏀 NBA", "🥊 UFC"], 1000.0))
    assert br == {"🏒 LNH": 1010.0, "🏈 NFL": 1000.0, "🏀 NBA": 1000.0, "🥊 UFC": 1000.0}   # en attente pas compté


def test_argent():
    assert ui._argent(1234.5) == "1 234,50 $" and ui._argent(-5, True) == "-5,00 $"
