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


FICHIER_COMPTEUR = "cache_oddspapi_compteur.csv"
LIMITE_MOIS = 250


def _mois() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/Toronto")).strftime("%Y-%m")


_CACHE_COMPTE: dict = {}


def utilisees_ce_mois() -> int:
    """Requêtes OddsPapi utilisées ce mois-ci (gardé sur GitHub, survit aux reboots). Relu au plus aux 5 min."""
    c = _CACHE_COMPTE.get(_mois())
    if c and time.time() - c[1] < 300:
        return c[0]
    n = _lire_compte()
    _CACHE_COMPTE[_mois()] = (n, time.time())
    return n


def _lire_compte() -> int:
    try:
        import memoire
        df, _ = memoire.lire(FICHIER_COMPTEUR)
        if df.empty or "mois" not in df:
            return 0
        d = df[df["mois"].astype(str) == _mois()]
        return int(d["requetes"].iloc[0]) if len(d) else 0
    except Exception:
        return 0


def _compter(n: int = 1, fixer: int | None = None) -> None:
    try:
        import memoire
        import pandas as pd
        df, sha = memoire.lire(FICHIER_COMPTEUR)
        mois = _mois()
        avant = 0
        if not df.empty and "mois" in df and (df["mois"].astype(str) == mois).any():
            avant = int(df.loc[df["mois"].astype(str) == mois, "requetes"].iloc[0])
        autres = df[df["mois"].astype(str) != mois] if not df.empty and "mois" in df else pd.DataFrame()
        total = fixer if fixer is not None else avant + n
        neuf = pd.concat([autres, pd.DataFrame([{"mois": mois, "requetes": total}])], ignore_index=True)
        memoire.ecrire(FICHIER_COMPTEUR, neuf, sha)
        _CACHE_COMPTE[mois] = (int(total), time.time())
    except Exception as err:
        print(f"[oddspapi] compteur pas sauvegardé : {err}", flush=True)


def _get(chemin: str, cle: str, **params):
    if utilisees_ce_mois() >= LIMITE_MOIS - 5:
        raise RuntimeError(f"limite du mois presque atteinte ({LIMITE_MOIS} requêtes) : on arrête jusqu'au mois prochain")
    params["apiKey"] = cle
    for essai in range(2):
        r = requests.get(f"{BASE}/{chemin}", params=params, timeout=30)
        _COMPTE["utilisees"] += 1
        # le site dit parfois combien il en reste : on se recale dessus
        reste = next((v for k, v in r.headers.items() if "remaining" in k.lower()), None)
        try:
            _compter(fixer=LIMITE_MOIS - int(reste)) if reste is not None else _compter(1)
        except ValueError:
            _compter(1)
        texte = r.text[:300].lower()
        if r.status_code in (401, 402, 403, 429) and any(m in texte for m in ("limit", "quota", "exceed", "plan")):
            _compter(fixer=LIMITE_MOIS)      # forfait du mois épuisé : on n'essaie plus avant le mois prochain
            raise RuntimeError("forfait OddsPapi du mois épuisé")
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
    lignes, n_tot, n_props, n_ec, types = [], 0, 0, {}, {}
    for ev in lst:
        nom = f"{ev['noms'][1]} @ {ev['noms'][0]}"
        for eq, d in ev["prix"].items():
            lignes.append({"Match": nom, "Type": "Gagnant", "Pari": eq, "Cote décimale": d, "Américaine": _us(d)})
        for l in ev["lignes"]:
            if not l["prop"]:
                k = f"{l['type']} / {l['periode'] or '-'}"
                types[k] = types.get(k, 0) + 1
            if l["type"] == "totals" and not l["prop"] and l["periode"] in ("result", "fulltime", ""):
                n_tot += 1
                if l["principale"]:
                    lignes.append({"Match": nom, "Type": "Total", "Pari": f"{l['issue']} {l['ligne']}",
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
            elif _est_ecart(l) or (l["type"] not in ("moneyline", "totals") and not l["prop"]
                                     and l["periode"] in ("result", "fulltime", "") and l["ligne"] is not None):
                # écarts : on montre tout (type exact, côté, handicap) pour vérifier la convention d'OddsPapi
                n_ec[nom] = n_ec.get(nom, 0) + 1
                if l["principale"] or n_ec[nom] <= 4:
                    lignes.append({"Match": nom, "Type": f"Écart ? ({l['type']})", "Pari": f"{l['issue']} {l['ligne']}",
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
            elif l["prop"]:
                n_props += 1
                if n_props <= 15:
                    lignes.append({"Match": nom, "Type": f"Prop ({l['type']})",
                                   "Pari": f"{l['joueur']} · {l['issue']} {l['ligne'] if l['ligne'] else ''}".strip(),
                                   "Cote décimale": l["prix"], "Américaine": _us(l["prix"])})
    resume = {"ligue": sport, "matchs": len(lst), "sites": [site], "marchés": n_tot, "props": n_props,
              "requêtes": _COMPTE["utilisees"],
              "types": dict(sorted(types.items(), key=lambda kv: -kv[1]))}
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
        try:   # jour du match, heure de l'Est (la liste contient aussi les matchs des prochains jours)
            jour = _dt.fromisoformat(str(info_m[3]).replace("Z", "+00:00")).astimezone(_ZI("America/Toronto")).date().isoformat()
        except (ValueError, TypeError):
            jour = ""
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
        out.append({"noms": (n1, n2), "prix": prix, "lignes": lignes, "jour": jour})
    print(f"[oddspapi] {sport} : {len(out)} matchs, {sum(len(e['lignes']) for e in out)} cotes {site}", flush=True)
    return out


_ECHECS: dict = {}   # (sport, jour) -> True : une erreur aujourd'hui = on ne réessaie pas avant demain


LIMITE_PINNACLE = 180   # Pinnacle seulement si le mois a encore de la place (bet365 passe en premier)
POIDS_PINNACLE = 0.7    # probabilité du marché = 70 % Pinnacle (le site le plus précis) + 30 % moyenne des sites


def gagnants(cle: str | None, sport: str, site: str = "bet365") -> list[dict]:
    """Cotes bet365 du jour (1 lecture par jour et par sport). Liste vide si pas de clé, erreur ou forfait épuisé.
    19 déc. : une erreur n'était pas gardée en mémoire, donc chaque clic dans l'app redemandait → forfait vidé."""
    if not cle or sport not in SPORTS:
        return []
    try:   # 20 déc. : seul le robot dépense les requêtes (pas Jérémy ni Gab quand ils ouvrent l'app)
        import parallele
        if parallele.lecture_seule():
            return []
    except Exception:
        pass
    if utilisees_ce_mois() >= (LIMITE_PINNACLE if site == "pinnacle" else LIMITE_MOIS - 5):
        return []
    maintenant = _dt.now(_ZI("America/Toronto"))
    if maintenant.hour < 12:
        return []          # une seule lecture par jour et par sport, à partir de midi (cotes plus stables)
    periode = str(maintenant.date())
    if _ECHECS.get((sport, periode, site)):
        return []
    try:
        return _gagnants(cle, sport, periode, site)
    except Exception as err:
        _ECHECS[(sport, periode, site)] = True
        print(f"[oddspapi] {sport} {site} : {err} (on réessaie demain)", flush=True)
        return []


def _sans_marge(a: int | None, b: int | None) -> float | None:
    """Probabilité du côté « a », marge du site enlevée. None s'il manque un côté."""
    if a is None or b is None:
        return None
    pa, pb = (100 / (a + 100) if a > 0 else -a / (-a + 100)), (100 / (b + 100) if b > 0 else -b / (-b + 100))
    return pa / (pa + pb) if pa + pb > 0 else None


def proba_pinnacle(lst: list[dict], marche: str, nom_dom: str, nom_vis: str, cote_choisie: bool,
                   ligne: float | None = None) -> float | None:
    """Probabilité « vraie » selon Pinnacle (marge enlevée) pour le gagnant (h2h) ou un total. None si absent.
    h2h : cote_choisie = True pour l'équipe à domicile. totals : True pour « plus de »."""
    if not lst:
        return None
    if marche == "h2h":
        a, b = cote_bet365(lst, nom_dom, nom_vis), cote_bet365(lst, nom_vis, nom_dom)
    elif marche == "totals" and ligne is not None:
        a, b = cote_total(lst, nom_dom, nom_vis, True, ligne), cote_total(lst, nom_dom, nom_vis, False, ligne)
    else:
        return None
    p = _sans_marge(a, b)
    if p is None:
        return None
    return p if cote_choisie else 1 - p


def avec_pinnacle(p_marche: float, p_pin: float | None) -> float:
    """Mélange la probabilité du marché (moyenne des sites) avec celle de Pinnacle, si on l'a."""
    if p_pin is None or not 0.01 < p_pin < 0.99:
        return p_marche
    return POIDS_PINNACLE * p_pin + (1 - POIDS_PINNACLE) * p_marche


def cote_bet365(lst: list[dict], nom_choisi: str, nom_autre: str, jour: str | None = None) -> int | None:
    """Cote américaine bet365 pour « nom_choisi gagne », ou None. On relie par le dernier mot du nom
    (« Canadiens », « Lightning », « Eagles ») et par la date du match."""
    if not lst or not nom_choisi:
        return None
    ev = _match(lst, nom_choisi, nom_autre, jour)
    if not ev:
        return None
    mot = lambda s: (_n(s).split() or [""])[-1]
    for nom_api, d in ev["prix"].items():
        if mot(nom_api) == mot(nom_choisi):
            return _us(d)
    return None


def _us(d: float) -> int | None:
    if not d or d <= 1:
        return None
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def _aujourdhui() -> str:
    return _dt.now(_ZI("America/Toronto")).date().isoformat()


def _match(lst: list[dict], nom_a: str, nom_b: str, jour: str | None = None) -> dict | None:
    """Le match de CE jour-là (deux équipes peuvent se revoir deux jours plus tard)."""
    mot = lambda s: (_n(s).split() or [""])[-1]
    a, b = mot(nom_a), mot(nom_b)
    jour = jour or _aujourdhui()
    for ev in lst:
        m = {mot(x) for x in ev["noms"]}
        if a in m and (not b or b in m) and (not ev.get("jour") or ev["jour"] == jour):
            return ev
    return None


def cote_total(lst: list[dict], nom_dom: str, nom_vis: str, plus: bool, ligne: float,
               jour: str | None = None) -> int | None:
    """Cote bet365 « plus/moins de X » (total du match complet). None si bet365 n'a pas cette ligne exacte."""
    ev = _match(lst, nom_dom, nom_vis, jour)
    if not ev:
        return None
    for l in ev["lignes"]:
        if l["type"] == "totals" and not l["prop"] and l["periode"] in ("result", "fulltime", "") \
                and l["ligne"] is not None and abs(float(l["ligne"]) - float(ligne)) < 1e-6 \
                and l["issue"] == ("Over" if plus else "Under"):
            return _us(l["prix"])
    return None


# Écarts (puck line, écart NBA/NFL). DÉSACTIVÉ tant qu'on n'a pas vu sur la page de test comment OddsPapi
# nomme ce marché et de quel côté il met le handicap : une mauvaise lecture donnerait la cote de l'autre côté.
ECARTS_BET365 = False
_TYPES_ECART = ("spreads", "spread", "handicap", "asianhandicap", "pointspread", "puckline", "runline")


def _est_ecart(l: dict) -> bool:
    t = str(l.get("type", "")).lower().replace("_", "").replace("-", "").replace(" ", "")
    return t in _TYPES_ECART and not l.get("prop") and l.get("periode") in ("result", "fulltime", "")


def cote_ecart(lst: list[dict], nom_dom: str, nom_vis: str, dom_choisi: bool, point: float,
               jour: str | None = None) -> int | None:
    """Cote bet365 d'un écart (ex. domicile −1,5). On suppose que le handicap d'OddsPapi est celui de l'équipe
    choisie ; on exige aussi que l'autre côté existe avec le handicap opposé (sinon : None, cote estimée)."""
    if not ECARTS_BET365:
        return None
    ev = _match(lst, nom_dom, nom_vis, jour)
    if not ev:
        return None
    voulu, autre = (("1", "Home"), ("2", "Away")) if dom_choisi else (("2", "Away"), ("1", "Home"))
    lignes = [l for l in ev["lignes"] if _est_ecart(l) and l["ligne"] is not None]
    for l in lignes:
        if l["issue"] in voulu and abs(float(l["ligne"]) - float(point)) < 1e-6:
            if any(m["issue"] in autre and abs(float(m["ligne"]) + float(point)) < 1e-6 for m in lignes):
                return _us(l["prix"])
    return None


# nos marchés de props -> noms possibles chez OddsPapi (vus le 19 déc. : « players-blocks » avec « 1+, 3+, 5+ »)
_PROPS = {"player_points": ["points"], "player_rebounds": ["rebounds"], "player_assists": ["assists"],
          "player_threes": ["threes", "threepointers", "3pointers", "threepointersmade"],
          "player_receptions": ["receptions"], "player_anytime_td": ["td", "touchdowns", "anytimetd"],
          "player_pass_yds": ["passingyards", "passyards"], "player_rush_yds": ["rushingyards", "rushyards"],
          "player_reception_yds": ["receivingyards", "receptionyards"],
          "player_shots_on_goal": ["shots", "shotsongoal", "sog"], "shots_on_goal": ["shots", "shotsongoal", "sog"],
          "player_points_1plus": ["points"], "points_1plus": ["points"],
          "goalie_saves": ["saves", "goaliesaves"], "player_total_saves": ["saves", "goaliesaves"]}


def _nom_normal(nom: str) -> list[str]:
    """« Stolarz, Anthony » -> [anthony, stolarz]."""
    nom = str(nom)
    if "," in nom:
        nom_f, _, prenom = nom.partition(",")
        nom = f"{prenom} {nom_f}"
    return _n(nom).split()


def _meme_joueur(a: str, b: str) -> bool:
    na, nb = _nom_normal(a), _nom_normal(b)
    if not na or not nb:
        return False
    return na == nb or (na[-1] == nb[-1] and na[0][:1] == nb[0][:1])


def cote_prop(lst: list[dict], nom_dom: str, nom_vis: str, joueur: str, marche: str, plus: bool,
              ligne: float | None, jour: str | None = None) -> int | None:
    """Cote bet365 d'une prop de joueur (même joueur, même stat, même ligne). None si introuvable.
    Deux formes chez OddsPapi : « playertotals-X » (plus/moins de 2.5) et « players-X » (« 3+ » = plus de 2.5)."""
    mots = _PROPS.get(str(marche))
    ev = _match(lst, nom_dom, nom_vis, jour)
    if not mots or not ev:
        return None
    for l in ev["lignes"]:
        if not l["prop"] or not l["joueur"] or not _meme_joueur(l["joueur"], joueur):
            continue
        t = l["type"].replace("_", "-").lower()
        issue = str(l["issue"]).strip()
        if any(t == f"players-{m}" for m in mots):
            if issue.endswith("+") and issue[:-1].isdigit():       # « 3+ » = plus de 2.5
                if plus and (ligne is None and issue == "1+" or ligne is not None
                             and abs(int(issue[:-1]) - 0.5 - float(ligne)) < 1e-6):
                    return _us(l["prix"])
            elif issue in ("Yes", "No") and (ligne is None or float(ligne) == 0.5):
                if issue == ("Yes" if plus else "No"):
                    return _us(l["prix"])
        if any(t == f"playertotals-{m}" for m in mots) and ligne is not None and l["ligne"] is not None \
                and abs(float(l["ligne"]) - float(ligne)) < 1e-6 and issue == ("Over" if plus else "Under"):
            return _us(l["prix"])
    return None
