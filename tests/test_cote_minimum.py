import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import equipes, ui


def test_cote_minimum_affichee_meme_si_cote_estimee(monkeypatch):
    monkeypatch.setattr(ui, "mode_cotes", lambda: "A")
    c = pd.DataFrame({"Book": ["bet365", "bet365 (cote typique)"], "type": ["prop", "prop"]})
    s = ui.seuils_edge(c, 0.03)
    assert s[0] == 0.03 and s[1] > 1                      # une cote estimée n'est toujours jamais misée
    mini = [equipes.cote_en_decimal(equipes.proba_vers_us(.4915 / (1 + ui.seuil_affiche(e)))) for e in s]
    assert mini[0] == mini[1] and abs(mini[1] - 2.10) < .011        # Simons : 2,10, pas 4,13
