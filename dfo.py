"""
Gardiens partants confirmés, lus sur Daily Faceoff (dailyfaceoff.com/starting-goalies/AAAA-MM-JJ).

Daily Faceoff n'a pas d'accès officiel pour les applis : on lit leur page comme un navigateur.
La lecture est volontairement prudente : si la page change ou bloque le bot, on ne trouve
simplement rien, et l'app garde sa propre estimation (comme avant). Rien ne plante.
"""
from __future__ import annotations

import json
import re
import unicodedata

import requests
import streamlit as st

URL = "https://www.dailyfaceoff.com/starting-goalies/{jour}"
STATUTS = {"confirmed": "confirmé", "likely": "probable", "expected": "probable", "unconfirmed": "non confirmé"}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalpha())


def _statut(v) -> str | None:
    v = str(v or "").strip().lower()
    for cle, fr in STATUTS.items():
        if v.startswith(cle):
            return fr
    return None


def _parcourir(obj, trouve: dict):
    """Cherche partout dans le JSON de la page des paires (gardien, statut)."""
    if isinstance(obj, dict):
        for cote in ("home", "away"):
            nom = obj.get(f"{cote}GoalieName") or obj.get(f"{cote}_goalie_name")
            if not nom:
                g = obj.get(f"{cote}Goalie")
                if isinstance(g, dict):
                    nom = g.get("name") or " ".join(x for x in (g.get("firstName"), g.get("lastName")) if x)
                elif isinstance(g, str):
                    nom = g
            statut = None
            for k in (f"{cote}NewsStrengthName", f"{cote}GoalieStatus", f"{cote}Status", f"{cote}_status",
                      f"{cote}StrengthName"):
                statut = statut or _statut(obj.get(k))
            if nom and statut:
                trouve[norm(nom)] = (str(nom), statut)
        # forme générique : {"name": "...", "status": "Confirmed"}
        nom = obj.get("goalieName") or obj.get("name")
        statut = _statut(obj.get("newsStrengthName") or obj.get("status") or obj.get("strengthName"))
        if isinstance(nom, str) and statut and len(nom.split()) >= 2:
            trouve.setdefault(norm(nom), (nom, statut))
        for v in obj.values():
            _parcourir(v, trouve)
    elif isinstance(obj, list):
        for v in obj:
            _parcourir(v, trouve)


def lire_page(html: str) -> dict[str, tuple[str, str]]:
    """{nom normalisé: (nom, statut)} à partir du HTML de la page."""
    trouve: dict = {}
    for m in re.finditer(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S):
        try:
            _parcourir(json.loads(m.group(1)), trouve)
        except ValueError:
            pass
    if not trouve:   # plan B : n'importe quel bloc JSON dans la page
        for m in re.finditer(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html, re.S):
            try:
                _parcourir(json.loads(m.group(1)), trouve)
            except ValueError:
                pass
    return trouve


@st.cache_data(ttl=10 * 60, show_spinner=False)
def gardiens_du_jour(jour: str) -> dict[str, tuple[str, str]]:
    try:
        r = requests.get(URL.format(jour=jour), timeout=15, headers={
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                          "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8"})
        if r.status_code != 200:
            print(f"[dailyfaceoff] réponse {r.status_code}", flush=True)
            return {}
        trouve = lire_page(r.text)
        print(f"[dailyfaceoff] {len(trouve)} gardiens lus "
              f"({sum(1 for _, s in trouve.values() if s == 'confirmé')} confirmés)", flush=True)
        return trouve
    except requests.RequestException as err:
        print(f"[dailyfaceoff] inaccessible : {err}", flush=True)
        return {}


def appliquer(reps, jour: str) -> int:
    """Met à jour le gardien de chaque équipe avec Daily Faceoff. Renvoie le nombre de gardiens confirmés."""
    dfo = gardiens_du_jour(jour)
    if not dfo:
        return 0
    cle2 = lambda nom: norm(str(nom).split()[-1]) + norm(nom)[:1]    # nom de famille + 1re lettre du prénom
    dfo2 = {cle2(v[0]): v for v in dfo.values()}
    confirmes = 0
    for m in reps:
        for t in (m.away, m.home):
            for g in t.goalies:          # on relie par le nom du gardien : pas besoin du nom d'équipe
                info = dfo.get(norm(g.name)) or dfo2.get(cle2(g.name))
                if not info or info[1] == "non confirmé":
                    continue
                t.probable_goalie = g.name
                if info[1] == "confirmé":
                    t.goalie_confidence, t.goalie_note = "confirmé", "Confirmé par Daily Faceoff"
                    confirmes += 1
                elif t.goalie_confidence != "élevée":
                    t.goalie_confidence, t.goalie_note = "moyenne", "Probable selon Daily Faceoff"
                break
    return confirmes
