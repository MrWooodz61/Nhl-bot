"""
Mémoire de l'app dans GitHub : ce qui a déjà été chargé (saisons, feuilles de match, combats UFC)
est gardé dans des fichiers cache_*.csv, pour ne redemander que ce qui manque.
"""
from __future__ import annotations

import pandas as pd

GH = {"lire": None, "ecrire": None}
MAX_LIGNES = 9000          # taille max d'un fichier (GitHub lit mal les fichiers de plus de 1 Mo)


def brancher(lire, ecrire) -> None:
    GH["lire"], GH["ecrire"] = lire, ecrire


def lire(fichier: str) -> tuple[pd.DataFrame, str | None]:
    if GH["lire"] is None:
        return pd.DataFrame(), None
    try:
        return GH["lire"](fichier)
    except Exception:
        return pd.DataFrame(), None


def ecrire(fichier: str, df: pd.DataFrame, sha: str | None) -> None:
    if GH["ecrire"] is None:
        return
    try:
        GH["ecrire"](fichier, df.tail(MAX_LIGNES), sha)
    except Exception:
        pass


def texte_id(x) -> str:
    """Identifiant en texte, même si le CSV l'a relu comme un nombre (401772.0 -> '401772')."""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return ""
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x)


def feuilles(ids: list[str], fichier: str, lire_une, en_parallele, max_nouvelles: int = 40) -> pd.DataFrame:
    """Lignes joueurs des feuilles de match demandées. Les feuilles déjà lues viennent de GitHub ;
    on lit au plus max_nouvelles feuilles manquantes par chargement (les plus récentes d'abord)."""
    ids = [texte_id(i) for i in ids]
    cache, sha = lire(fichier)
    if not cache.empty and "match_id" in cache:
        cache["match_id"] = cache["match_id"].map(texte_id)
    else:
        cache = pd.DataFrame(columns=["match_id"])
    connus = set(cache["match_id"])
    manquants = [i for i in ids if i not in connus][::-1][:max_nouvelles]
    res = en_parallele(lambda mid: (mid, lire_une(mid)), manquants) if manquants else []
    nouvelles = [dict(l, match_id=mid) for mid, lst in res for l in (lst or [])]
    # une feuille vide (match sans stats) est notée pour ne pas la redemander
    vides = [{"match_id": mid} for mid, lst in res if not lst]
    if nouvelles or vides:
        cache = pd.concat([cache, pd.DataFrame(nouvelles + vides)], ignore_index=True)
        ecrire(fichier, cache, sha)
    voulu = set(ids)
    return cache[cache["match_id"].isin(voulu) & cache.drop(columns=["match_id"]).notna().any(axis=1)].copy() \
        if len(cache.columns) > 1 else pd.DataFrame()


def mises_ouvertes_autres(fichiers: tuple[str, ...], exclu: str, modele: str | None = None) -> dict:
    """{jour du match: total misé ($)} des paris en attente des autres sports. Gardé 2 minutes."""
    import streamlit as st

    @st.cache_data(ttl=2 * 60, show_spinner=False)
    def _somme(fichiers, exclu, modele):
        total: dict = {}
        for f in fichiers:
            if f == exclu:
                continue
            a, _ = lire(f)
            if not a.empty and {"statut", "mise", "date"} <= set(a.columns):
                o = a[a["statut"] == "En attente"]
                if modele and "modele" in o:
                    o = o[o["modele"].astype(str) == modele]
                for j, m in o.groupby(o["date"].astype(str))["mise"].sum().items():
                    total[j] = total.get(j, 0.0) + float(m)
        return total
    return _somme(tuple(fichiers), exclu, modele)


def gains_autres(fichiers: tuple[str, ...], exclu: str) -> float:
    """Gains réglés des autres sports (pour « Tous les sports »). Gardé 5 minutes en mémoire."""
    import streamlit as st

    @st.cache_data(ttl=5 * 60, show_spinner=False)
    def _somme(fichiers, exclu):
        total = 0.0
        for f in fichiers:
            if f == exclu:
                continue
            a, _ = lire(f)
            if not a.empty and "statut" in a:
                total += a.loc[a["statut"].isin(["Gagné", "Perdu", "Remboursé", "Annulé"]), "gain"].astype(float).sum()
        return float(total)
    return _somme(tuple(fichiers), exclu)
