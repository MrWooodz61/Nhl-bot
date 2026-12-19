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
            quand = next((str(obj.get(k)) for k in (f"{cote}NewsCreatedAt", f"{cote}NewsUpdatedAt",
                                                    f"{cote}GoalieUpdatedAt", f"{cote}UpdatedAt")
                           if obj.get(k)), "")
            if nom and statut:
                trouve[norm(nom)] = (str(nom), statut, quand)
        # forme générique : {"name": "...", "status": "Confirmed"}
        nom = obj.get("goalieName") or obj.get("name")
        statut = _statut(obj.get("newsStrengthName") or obj.get("status") or obj.get("strengthName"))
        if isinstance(nom, str) and statut and len(nom.split()) >= 2:
            trouve.setdefault(norm(nom), (nom, statut, str(obj.get("newsCreatedAt") or obj.get("updatedAt") or "")))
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


LU_A: dict = {}   # jour -> heure de la dernière lecture réussie de la page


def _nom_famille(nom: str) -> str:
    """Nom de famille sans accents, sans « Jr. » ni initiales : « Ukko-Pekka Luukkonen » -> luukkonen."""
    mots = [m for m in re.split(r"[\s.]+", str(nom)) if m and norm(m) not in ("jr", "sr", "ii", "iii")]
    return norm(mots[-1]) if mots else ""


def frais(quand: str, heures: float = 18) -> bool:
    """Vrai si l'annonce date de moins de 18 h (ou si la page ne donne pas d'heure)."""
    from datetime import datetime, timezone
    if not quand:
        return True
    try:
        t = datetime.fromisoformat(str(quand).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t).total_seconds() < heures * 3600
    except ValueError:
        return True


@st.cache_data(ttl=10 * 60, show_spinner=False)
def gardiens_du_jour(jour: str) -> dict[str, tuple]:
    try:
        r = requests.get(URL.format(jour=jour), timeout=15, headers={
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                          "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
            "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8"})
        if r.status_code != 200:
            print(f"[dailyfaceoff] réponse {r.status_code}", flush=True)
            return {}
        trouve = lire_page(r.text)
        if trouve:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            LU_A[jour] = datetime.now(ZoneInfo("America/Toronto")).strftime("%H:%M")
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
    # Les deux sites n'écrivent pas toujours le nom pareil (« J. Fowler » / « Jacob Fowler »,
    # accents, « Jr. »). On essaie : nom complet, puis nom de famille + initiale, puis nom de famille seul
    # (seulement s'il est unique, pour ne jamais confondre deux gardiens).
    cle2 = lambda nom: _nom_famille(nom) + norm(nom)[:1]
    dfo2 = {cle2(v[0]): v for v in dfo.values()}
    par_famille: dict = {}
    for v in dfo.values():
        par_famille.setdefault(_nom_famille(v[0]), []).append(v)
    confirmes = 0
    relies = set()
    for m in reps:
        for t in (m.away, m.home):
            for g in t.goalies:          # on relie par le nom du gardien : pas besoin du nom d'équipe
                seul = par_famille.get(_nom_famille(g.name), [])
                info = dfo.get(norm(g.name)) or dfo2.get(cle2(g.name)) or (seul[0] if len(seul) == 1 else None)
                if not info or info[1] == "non confirmé":
                    continue
                relies.add(norm(info[0]))
                if len(info) > 2 and not frais(info[2]):
                    continue             # annonce trop vieille (d'hier) : on ne s'y fie pas
                t.probable_goalie = g.name
                if info[1] == "confirmé":
                    t.goalie_confidence, t.goalie_note = "confirmé", "Confirmé par Daily Faceoff"
                    confirmes += 1
                elif t.goalie_confidence != "élevée":
                    t.goalie_confidence, t.goalie_note = "moyenne", "Probable selon Daily Faceoff"
                break
    oublies = [v[0] for v in dfo.values() if norm(v[0]) not in relies and v[1] != "non confirmé"]
    if oublies:
        print(f"[dailyfaceoff] gardiens pas reliés à une équipe : {oublies}", flush=True)
    return confirmes
