import pandas as pd
import ui


def test_nouveau_depart_21_dec():
    bk = pd.DataFrame([
        {"date": "2026-12-20", "match": "A @ B", "selection": "x", "modele": "v3", "statut": "Gagné"},
        {"date": "2026-12-21", "match": "CBJ @ PHI", "selection": "y", "modele": "v3", "statut": "En attente"},
        {"date": "2026-12-21", "match": "STL @ FLA", "selection": "FLA -1.5", "modele": "v3", "statut": "En attente"},
        {"date": "2026-12-22", "match": "C @ D", "selection": "z", "modele": "v3", "statut": "En attente"},
        {"date": "2026-12-21", "match": "E @ F", "selection": "w", "modele": "v2", "statut": "Perdu"},
    ])
    r = ui.depuis_v2(bk)
    assert list(r["selection"]) == ["y", "z"]
