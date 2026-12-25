"""25 déc. : paris de match suivis, jamais misés (NBA, NFL, LNH)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
import parallele, ui


def _cand():
    return pd.DataFrame([
        {"Match": "A @ B", "Sélection": "A gagne", "Marché": "Gagnant", "type": "équipe", "joueur": None, "Edge": 0.05, "Cote": 110, "p_bot": 0.5, "Note": "", "Book": "bet365"},
        {"Match": "A @ B", "Sélection": "Plus de 220.5", "Marché": "Total", "type": "équipe", "joueur": None, "Edge": 0.04, "Cote": 105, "p_bot": 0.5, "Note": "x", "Book": "bet365"},
        {"Match": "A @ B", "Sélection": "J · plus de 4.5 passes", "Marché": "Prop", "type": "prop", "joueur": "J", "Edge": 0.04, "Cote": 105, "p_bot": 0.5, "Note": "", "Book": "bet365"},
        {"Match": "C @ D", "Sélection": "C gagne", "Marché": "Gagnant", "type": "équipe", "joueur": None, "Edge": 0.01, "Cote": 105, "p_bot": 0.5, "Note": "", "Book": "bet365"}])


def test_jamais_mise_et_un_seul_par_match():
    c = _cand()
    reste = ui.separer_matchs(c, c[c["Edge"] >= 0.03])
    assert list(reste["type"]) == ["prop"]
    assert list(ui.matchs_suivis(c)["Sélection"]) == ["A gagne"]
    assert c["Note"].iloc[0].startswith("pari de match") and c["Note"].iloc[1] == "x" and c["Note"].iloc[2] == ""
    assert ui.matchs_suivis(_cand()).empty and ui.matchs_suivis(None).empty
    vide = c.iloc[0:0].copy()
    assert ui.separer_matchs(vide, vide).empty


def test_note_dans_les_suivis_sans_toucher_au_reste(monkeypatch):
    monkeypatch.setattr(parallele, "lecture_seule", lambda: False)
    monkeypatch.setattr(parallele, "cotes_vieilles", lambda: False)
    bk = pd.DataFrame([{"date": "2026-12-20", "match": "X @ Y", "marche": "Écart", "selection": "X -3", "cote": -110, "mise": 10.0,
                        "statut": "En attente", "gain": 0.0, "note": "", "modele": ui.MODELE}])
    d = {"date": "2026-12-25", "match": "A @ B", "marche": "Gagnant", "selection": "A gagne", "cote": 110, "mise": 15.0, "statut": "En attente", "gain": 0.0}
    b, ch = ui.ajouter_suivis(bk, [], lambda r: True, matchs=[d])
    assert ch and list(b["statut"]) == ["En attente", "Suivi"] and b["note"].iloc[1] == ui.NOTE_MATCH and b["mise"].iloc[1] == 10
    b2, ch2 = ui.ajouter_suivis(b, [], lambda r: True, matchs=[d])
    assert not ch2 and len(b2) == 2                       # pas noté deux fois


def test_onglet_matchs_dit_suivi():
    c = _cand()
    top = ui.separer_matchs(c, c[c["Edge"] >= 0.03])
    t = ui.tableau_matchs(c, top)["A @ B"].set_index("Pari")[""]
    assert t["Gagnant · A gagne"] == "🏟️ suivi" and t["Total · Plus de 220.5"] == "👀 proche"


def test_groupe_a_part():
    b = pd.DataFrame({"statut": "Suivi", "date": "2026-12-25", "note": [ui.NOTE_MATCH, ui.NOTE_ANCIENNE], "edge": [0.05, 0.04]})
    g = {t: len(d) for t, _, d in ui.groupes_suivis(b)}
    assert g["🏟️ Paris de match"] == 1 and g["👀 Avantage trop petit"] == 0


def test_aucun_pari_proche_ne_plante_pas():
    """25 déc. : rien de proche, mais un suivi à part (ancienne méthode) : la page plantait (« Sélection »)."""
    c = _cand().assign(Edge=-0.2)
    p = ui.paris_proches(c, _cand().iloc[[2]], 0.12)
    assert p.empty and "Sélection" in p.columns
    assert len(ui.paris_proches(_cand(), _cand().iloc[[2]], 0.12)) == 3
