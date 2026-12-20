"""MoneyPuck (moneypuck.com) : buts attendus (xG) de chaque équipe de la LNH.

Les buts marqués dépendent beaucoup de la chance (rebonds, gardien chaud). Les buts ATTENDUS mesurent la
qualité des chances créées et accordées : c'est plus stable et ça prédit mieux les prochains matchs.
Le bot mélange les deux (moitié-moitié). Si MoneyPuck ne répond pas, le bot fait comme avant.
"""
from datetime import date
import io

import pandas as pd
import requests
import streamlit as st

URL = "https://moneypuck.com/moneypuck/playerData/seasonSummary/{saison}/regular/teams.csv"
POIDS_XG = 0.5   # part des buts attendus dans le modèle (le reste : les vrais buts)


def _saison(jour: date) -> int:
    """MoneyPuck nomme la saison par son année de début (2026-27 -> 2026)."""
    return jour.year if jour.month >= 8 else jour.year - 1


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _lire(saison: int) -> dict:
    r = requests.get(URL.format(saison=saison), timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200:
        raise RuntimeError(f"réponse {r.status_code}")
    t = pd.read_csv(io.StringIO(r.text))
    t = t[t["situation"] == "all"]
    out = {}
    for _, x in t.iterrows():
        mj = float(x["games_played"] or 0)
        if mj >= 5:
            out[str(x["team"])] = {"xgf": float(x["xGoalsFor"]) / mj, "xga": float(x["xGoalsAgainst"]) / mj, "mj": mj}
    print(f"[moneypuck] {len(out)} équipes lues (saison {saison})", flush=True)
    return out


def equipes(jour: date) -> dict:
    """{abréviation LNH: {xgf, xga par match}}. Vide si le site ne répond pas (le bot fait alors comme avant)."""
    try:
        return _lire(_saison(jour))
    except Exception as err:
        print(f"[moneypuck] inaccessible : {err}", flush=True)
        return {}


def forces_melangees(forces: dict, xg: dict) -> dict:
    """Force d'équipe (en buts par match) : moitié résultats réels, moitié différentiel de buts attendus."""
    if len(xg) < 20:
        return forces
    diff = {e: v["xgf"] - v["xga"] for e, v in xg.items()}
    moy = sum(diff.values()) / len(diff)
    return {e: (1 - POIDS_XG) * f + POIDS_XG * (diff[e] - moy) if e in diff else f for e, f in forces.items()}
