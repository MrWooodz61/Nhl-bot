"""compare_props.py — Props LNH : chances du marché = moyenne de plusieurs sites (22 déc., version 3.3).

Avant, un seul site (surtout Bally Bet) servait de référence. Maintenant : moyenne des vrais sites, un seul vote pour
les sites qui copient les mêmes cotes, prix aberrants ignorés, et au moins MIN_SITES avis pour juger une prop.
À chaque passage du robot, on note l'ancienne et la nouvelle méthode dans compare_props_lnh_AAAA-MM-JJ.csv (la dernière
valeur avant le match reste) pour les comparer avec les vrais résultats. Aucune requête de plus.
"""
from __future__ import annotations

import pandas as pd

COLONNES = ["jour", "match", "joueur", "marche", "ligne", "site_ref", "site_pari", "cote", "p_un_site", "p_moyenne", "p_autres",
            "n_sites", "p_hist", "sites"]
MIN_SITES = 2          # il faut au moins 2 avis indépendants
ECART_MAX = 0.08       # prix à plus de 8 points de la médiane (3 avis et plus) = vieux ou faux prix, ignoré
# Pas de vraies cotes en argent : fantasy (prix fixes) et sites à jetons
FAUX_SITES = ("prizepicks", "underdog", "sleeper", "dabble", "pick6", "parlayplay", "thrillzz", "fliff", "sportzino",
              "rebet")
# Cotes identiques vérifiées le 22 déc. (99 à 100 % des props) : un seul vote par groupe
COPIES = {"unibet": "ballybet", "betparx": "ballybet", "elabet": "bet99", "jazzsports": "heritagesports"}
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


def vrai_site(book) -> bool:
    n = _norm(book)
    return n != "betr" and not any(x in n for x in FAUX_SITES)      # « betr » exact : BetRivers est un vrai site


def _groupe(book) -> str:
    n = _norm(book)
    return COPIES.get(n, n)


def comparer(sites: list[dict], site_choisi: str) -> dict:
    """Moyenne des sites, et moyenne des AUTRES sites (sans celui de l'ancienne méthode)."""
    p = {}
    for s in sites or []:
        if s.get("over") is not None and vrai_site(s["book"]):
            p.setdefault(_groupe(s["book"]), proba_site(s["over"], s.get("under")))
    if len(p) >= 3:
        v = sorted(p.values()); k = len(v) // 2
        med = v[k] if len(v) % 2 else (v[k - 1] + v[k]) / 2
        p = {a: b for a, b in p.items() if abs(b - med) <= ECART_MAX}
    autres = [v for k, v in p.items() if k != _groupe(site_choisi)]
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
                    "p_un_site": round(float(r["p_un_site"]), 4), **comparer(sites, r["site_ref"]),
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
