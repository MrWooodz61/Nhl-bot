"""compare_props.py — Props LNH : chances selon UN site (méthode actuelle) ou selon la MOYENNE des sites (22 déc.).

Comparaison seulement : ce fichier ne change AUCUN pari. À chaque passage du robot, il note les deux calculs pour
chaque prop LNH dont le match n'est pas commencé. La dernière valeur avant le match reste. On jugera avec les vrais
résultats vers le 18 janvier. Un petit fichier par jour : compare_props_lnh_AAAA-MM-JJ.csv. Aucune requête de plus.
"""
from __future__ import annotations

import pandas as pd

COLONNES = ["jour", "match", "joueur", "marche", "ligne", "site_ref", "site_pari", "cote", "p_un_site", "p_moyenne", "p_autres",
            "n_sites", "p_hist", "sites"]
CLE = ["match", "joueur", "marche", "ligne"]


def _imp(c) -> float:
    c = float(c)
    return -c / (-c + 100) if c < 0 else 100 / (c + 100)


def proba_site(over, under) -> float:
    """Même règle que la méthode actuelle : marge enlevée avec les 2 côtés, sinon marge de 8 %."""
    o = _imp(over)
    return o / (o + _imp(under)) if under is not None and under == under else o / 1.08


def _norm(s) -> str:
    return "".join(c for c in str(s).lower() if c.isalnum())


def comparer(sites: list[dict], site_choisi: str) -> dict:
    """Moyenne de tous les sites, et moyenne des AUTRES sites (sans celui de la méthode actuelle)."""
    p = {}
    for s in sites or []:
        if s.get("over") is not None:
            p.setdefault(_norm(s["book"]), proba_site(s["over"], s.get("under")))
    autres = [v for k, v in p.items() if k != _norm(site_choisi)]
    return {"p_moyenne": round(sum(p.values()) / len(p), 4) if p else None,
            "p_autres": round(sum(autres) / len(autres), 4) if autres else None, "n_sites": len(p)}


def tableau(cand: pd.DataFrame, jour: str) -> pd.DataFrame:
    if cand is None or cand.empty or "sites" not in cand:
        return pd.DataFrame(columns=COLONNES)
    out = []
    for r in cand[cand["type"] == "prop"].to_dict("records"):
        sites = r["sites"] if isinstance(r["sites"], list) else []
        out.append({"jour": jour, "match": r["Match"], "joueur": r["joueur"], "marche": r["Marché"],
                    "ligne": float(r["point"]), "site_ref": r["site_ref"], "site_pari": r["Book"], "cote": int(r["Cote"]),
                    "p_un_site": round(float(r["p_marche"]), 4), **comparer(sites, r["site_ref"]),
                    "p_hist": round(float(r["p_hist"]), 4),
                    "sites": ";".join(f"{s['book']}:{s['over']}/{'' if s.get('under') is None else s['under']}"
                                      for s in sites)})
    return pd.DataFrame(out, columns=COLONNES)


def noter(cand: pd.DataFrame, jour: str, gh_lire, gh_ecrire) -> bool:
    import parallele
    if parallele.lecture_seule():
        return False
    neuf = tableau(cand, jour)
    if neuf.empty:
        return False
    fichier = f"compare_props_lnh_{jour}.csv"
    ancien, sha = gh_lire(fichier)
    if ancien is not None and not ancien.empty and set(COLONNES) <= set(ancien.columns):
        tout = pd.concat([ancien[COLONNES], neuf], ignore_index=True)
    else:
        ancien, tout = None, neuf
    tout["ligne"] = tout["ligne"].astype(float)
    tout = tout.drop_duplicates(CLE, keep="last").sort_values(CLE).reset_index(drop=True)
    if ancien is not None and tout.to_csv(index=False) == ancien[COLONNES].to_csv(index=False):
        return False                     # rien de nouveau : pas d'écriture inutile
    return bool(gh_ecrire(fichier, tout, sha))
