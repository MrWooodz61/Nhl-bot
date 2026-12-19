"""OddsPapi (oddspapi.io) : test des cotes bet365.

Plan gratuit = 250 requêtes PAR MOIS. Ce module ne fait rien tout seul : il est appelé seulement
quand tu appuies sur le bouton de test (4 requêtes la 1re fois, puis 1 par test grâce à la mémoire).
"""
import time

import requests
import streamlit as st

BASE = "https://api.oddspapi.io/v4"
SPORTS = {"LNH": (15, "nhl"), "NBA": (11, "nba"), "NFL": (14, "nfl")}
_COMPTE = {"utilisees": 0}


def _get(chemin: str, cle: str, **params):
    params["apiKey"] = cle
    for essai in range(2):
        r = requests.get(f"{BASE}/{chemin}", params=params, timeout=30)
        _COMPTE["utilisees"] += 1
        if r.status_code == 429 and essai == 0:
            time.sleep(1.5)
            continue
        if r.status_code != 200:
            raise RuntimeError(f"{chemin} : erreur {r.status_code} · {r.text[:200]}")
        return r.json()
    raise RuntimeError(f"{chemin} : trop de demandes")


@st.cache_resource(ttl=7 * 24 * 3600, show_spinner=False)
def _ligue(cle: str, sport_id: int, mot: str) -> tuple[int, str]:
    """ID de la ligue (NHL, NBA, NFL). Gardé 7 jours : 1 requête par semaine."""
    lst = _get("tournaments", cle, sportId=sport_id)
    for t in lst:
        nom = f"{t.get('tournamentSlug', '')} {t.get('tournamentName', '')}".lower()
        if mot in nom.split() or nom.startswith(mot) or f" {mot}" in nom:
            return int(t["tournamentId"]), str(t.get("tournamentName"))
    raise RuntimeError(f"Ligue « {mot} » introuvable : " + ", ".join(str(t.get("tournamentName")) for t in lst[:15]))


@st.cache_resource(ttl=7 * 24 * 3600, show_spinner=False)
def _marches(cle: str) -> dict:
    """{marketId: info}. Gardé 7 jours : 1 requête par semaine."""
    return {int(m["marketId"]): m for m in _get("markets", cle)}


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def _matchs(cle: str, ligue: int) -> dict:
    """{fixtureId: 'VIS @ DOM'} des matchs à venir. Gardé 3 h."""
    lst = _get("fixtures", cle, tournamentId=ligue, statusId=0)
    out = {}
    for f in lst:
        a = f.get("participant2Abbr") or f.get("participant2ShortName") or f.get("participant2Name")
        h = f.get("participant1Abbr") or f.get("participant1ShortName") or f.get("participant1Name")
        out[str(f["fixtureId"])] = (f"{a} @ {h}", f.get("participant1Name"), f.get("participant2Name"), f.get("startTime"))
    return out


def tester(cle: str, sport: str = "LNH", site: str = "bet365") -> tuple[list[dict], dict]:
    """Ce que le bot reçoit de bet365 : gagnants, totaux et quelques props, pour comparer avec ton app.
    Utilise la même lecture que le bot (pas de requête de plus si elle est déjà faite aujourd'hui)."""
    _COMPTE["utilisees"] = 0
    lst = _gagnants(cle, sport, str(_dt.now(_ZI("America/Toronto")).date()))
    lignes, n_tot, n_props = [], 0, 0
    for ev in lst:
        nom = f"{ev['noms'][1]} @ {ev['noms'][0]}"
        for eq, d in ev["prix"].items():
            lignes.append({"Match": nom, "Type": "Gagnant", "Pari": eq, "Cote décimale": d, "Américaine": _us(d)})
        for l in ev["lignes"]:
            if l["type"] == "totals" and not l["prop"] and l["periode"] in ("result", "fulltime", ""):
                n_tot += 1
                if l["principale"]:
                    lignes.append({"Match": nom, "Type": "Total", "Pari": f"{l['issue']} {l['ligne']}",
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
            elif l["prop"]:
                n_props += 1
                if n_props <= 15:
                    lignes.append({"Match": nom, "Type": f"Prop ({l['type']})",
                                   "Pari": f"{l['joueur']} · {l['issue']} {l['ligne'] if l['ligne'] else ''}".strip(),
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
    resume = {"ligue": sport, "matchs": len(lst), "sites": [site], "marchés": n_tot, "props": n_props,
              "requêtes": _COMPTE["utilisees"]}
    return lignes, resume


# ---------------------------------------------------------------------------
# Cotes bet365 « gagnant du match » utilisées par le bot (vérifiées le 19 déc. : 2,41 vs 2,42 dans l'app)
# Budget : 1 requête par sport et par jour, à partir de midi (environ 90 à 120 par mois avec les tests).
# ---------------------------------------------------------------------------
import unicodedata as _ud
from datetime import datetime as _dt
from zoneinfo import ZoneInfo as _ZI


def _n(s) -> str:
    s = _ud.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum() or c == " ").strip()


@st.cache_data(ttl=14 * 3600, show_spinner=False)
def _gagnants(cle: str, sport: str, _periode: str, site: str = "bet365") -> list[dict]:
    """Tous les marchés bet365 de tous les matchs à venir de la ligue (UNE requête).
    [{noms: (domicile, visiteur), prix: {équipe: décimale}, lignes: [marché, période, ligne, issue, joueur, prix, principale]}]"""
    sport_id, mot = SPORTS[sport]
    ligue, _ = _ligue(cle, sport_id, mot)
    marches = _marches(cle)
    matchs = _matchs(cle, ligue)
    data = _get("odds-by-tournaments", cle, tournamentIds=ligue, bookmakers=site)
    evts = data if isinstance(data, list) else data.get("data", [data])
    out = []
    for ev in evts:
        info_m = matchs.get(str(ev.get("fixtureId")))
        if not info_m:
            continue
        n1, n2 = info_m[1], info_m[2]          # participant1 = domicile, participant2 = visiteur
        prix, lignes = {}, []
        for _, b in (ev.get("bookmakerOdds") or {}).items():
            for mid, mk in (b.get("markets") or {}).items():
                info = marches.get(int(mid), {})
                type_ = str(info.get("marketType", ""))
                periode = str(info.get("period", ""))
                noms_issues = {int(o["outcomeId"]): str(o.get("outcomeName")) for o in info.get("outcomes", [])}
                for oid, oc in (mk.get("outcomes") or {}).items():
                    try:
                        issue = noms_issues.get(int(oid), str(oid))
                    except ValueError:
                        issue = str(oid)
                    for _, pl in (oc.get("players") or {}).items():
                        if not pl.get("price"):
                            continue
                        # « 3.5/over » : la ligne et le côté sont aussi dans l'étiquette du site
                        etiq = str(pl.get("bookmakerOutcomeId") or "").lower()
                        if issue not in ("Over", "Under", "Yes", "No") and ("over" in etiq or "under" in etiq):
                            issue = "Over" if "over" in etiq else "Under"
                        lignes.append({"type": type_, "periode": periode, "ligne": info.get("handicap"),
                                       "prop": bool(info.get("playerProp")), "issue": issue,
                                       "joueur": pl.get("playerName"), "prix": float(pl["price"]),
                                       "principale": bool(pl.get("mainLine"))})
                        if type_ == "moneyline" and not info.get("playerProp") and periode in ("result", "fulltime", ""):
                            if issue in ("1", "Home"):
                                prix[n1] = float(pl["price"])
                            elif issue in ("2", "Away"):
                                prix[n2] = float(pl["price"])
        out.append({"noms": (n1, n2), "prix": prix, "lignes": lignes})
    print(f"[oddspapi] {sport} : {len(out)} matchs, {sum(len(e['lignes']) for e in out)} cotes bet365", flush=True)
    return out


def gagnants(cle: str | None, sport: str) -> list[dict]:
    """Cotes bet365 du jour (2 lectures par jour au plus). Liste vide si pas de clé ou erreur."""
    if not cle or sport not in SPORTS:
        return []
    maintenant = _dt.now(_ZI("America/Toronto"))
    if maintenant.hour < 12:
        return []          # une seule lecture par jour et par sport, à partir de midi (cotes plus stables)
    periode = str(maintenant.date())
    try:
        return _gagnants(cle, sport, periode)
    except Exception as err:
        print(f"[oddspapi] {sport} : {err}", flush=True)
        return []


def cote_bet365(lst: list[dict], nom_choisi: str, nom_autre: str) -> int | None:
    """Cote américaine bet365 pour « nom_choisi gagne », ou None. On relie par le dernier mot du nom
    (« Canadiens », « Lightning », « Eagles ») : les deux sites n'écrivent pas les noms pareil."""
    if not lst or not nom_choisi:
        return None
    mot = lambda s: (_n(s).split() or [""])[-1]
    a, b = mot(nom_choisi), mot(nom_autre)
    for ev in lst:
        n1, n2 = ev["noms"]
        m1, m2 = mot(n1), mot(n2)
        for nom_api, m in ((n1, m1), (n2, m2)):
            autre = m2 if nom_api == n1 else m1
            if m == a and (not b or autre == b):
                d = ev["prix"].get(nom_api)
                if d and d > 1:
                    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))
    return None


def _us(d: float) -> int | None:
    if not d or d <= 1:
        return None
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def _match(lst: list[dict], nom_a: str, nom_b: str) -> dict | None:
    mot = lambda s: (_n(s).split() or [""])[-1]
    a, b = mot(nom_a), mot(nom_b)
    for ev in lst:
        m = {mot(x) for x in ev["noms"]}
        if a in m and (not b or b in m):
            return ev
    return None


def cote_total(lst: list[dict], nom_dom: str, nom_vis: str, plus: bool, ligne: float) -> int | None:
    """Cote bet365 « plus/moins de X » (total du match complet). None si bet365 n'a pas cette ligne exacte."""
    ev = _match(lst, nom_dom, nom_vis)
    if not ev:
        return None
    for l in ev["lignes"]:
        if l["type"] == "totals" and not l["prop"] and l["periode"] in ("result", "fulltime", "") \
                and l["ligne"] is not None and abs(float(l["ligne"]) - float(ligne)) < 1e-6 \
                and l["issue"] == ("Over" if plus else "Under"):
            return _us(l["prix"])
    return None


# nos marchés de props -> mot du marché chez OddsPapi (« playertotals-points », « players-td »…)
_PROPS = {"player_points": "points", "player_rebounds": "rebounds", "player_assists": "assists",
          "player_threes": "threes", "player_receptions": "receptions", "player_anytime_td": "td",
          "player_pass_yds": "passingyards", "player_rush_yds": "rushingyards",
          "player_reception_yds": "receivingyards", "player_shots_on_goal": "shotsongoal",
          "shots_on_goal": "shotsongoal", "player_points_1plus": "points", "points_1plus": "points",
          "goalie_saves": "saves", "player_total_saves": "saves"}


def _meme_joueur(a: str, b: str) -> bool:
    na, nb = _n(a).split(), _n(b).split()
    if not na or not nb:
        return False
    return na == nb or (na[-1] == nb[-1] and na[0][:1] == nb[0][:1])


def cote_prop(lst: list[dict], nom_dom: str, nom_vis: str, joueur: str, marche: str, plus: bool,
              ligne: float | None) -> int | None:
    """Cote bet365 d'une prop de joueur (même joueur, même stat, même ligne). None si introuvable."""
    mot = _PROPS.get(str(marche))
    ev = _match(lst, nom_dom, nom_vis)
    if not mot or not ev:
        return None
    oui_non = ligne is None or float(ligne) == 0.5 and mot in ("td", "points")
    for l in ev["lignes"]:
        if not l["prop"] or not l["joueur"] or not _meme_joueur(l["joueur"], joueur):
            continue
        t = l["type"].replace("_", "-")
        if oui_non and t == f"players-{mot}" and l["issue"] == ("Yes" if plus else "No"):
            return _us(l["prix"])
        if t == f"playertotals-{mot}" and ligne is not None and l["ligne"] is not None \
                and abs(float(l["ligne"]) - float(ligne)) < 1e-6 and l["issue"] == ("Over" if plus else "Under"):
            return _us(l["prix"])
    return None
