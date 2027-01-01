"""
Pages NFL et NBA du bot de paris (Streamlit).

Données : ESPN (calendrier, scores, quart-arrière partant, blessures) — gratuit, non officiel.
Cotes   : PropLine (football_nfl) — même clé que pour la LNH.
Modèle  : forces d'équipe (régression ridge sur l'écart de points) + ajustement quart-arrière,
          mélangé avec la probabilité du marché.
"""
from __future__ import annotations

import time
import unicodedata
from datetime import date, datetime, timedelta
from math import erf, exp, log, sqrt
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import streamlit as st

import parallele as parallele_

import ui

TZ = ZoneInfo("America/Toronto")
SPORTS = {
    "NFL": dict(espn="football/nfl", propline="football_nfl", lam=4.0, penalite=4.0, icone="🏈",
                fichier="bankroll_nfl.csv", debut=(9, 1), sd_min=9.0, cle="QB", cle_txt="quart-arrière",
                nb_cles=1, jours=0, unite="points"),
    "NBA": dict(espn="basketball/nba", propline="basketball_nba", lam=6.0, penalite=3.0, icone="🏀",
                fichier="bankroll_nba.csv", debut=(10, 1), sd_min=12.0, cle="Vedette", cle_txt="vedette",
                nb_cles=2, jours=0, unite="points"),
}
FICHIERS_BANKROLL = ["bankroll_lnh.csv", "bankroll_nfl.csv", "bankroll_nba.csv", "bankroll_ufc.csv"]


def espn(sp: str) -> str:
    return f"https://site.api.espn.com/apis/site/v2/sports/{SPORTS[sp]['espn']}"


def propline(sp: str) -> str:
    return f"https://api.prop-line.com/v1/sports/{SPORTS[sp]['propline']}"

PRIOR_MATCHS = 4          # pour les totaux : une équipe avec peu de matchs reste proche de la moyenne
COTE_MIN_US, COTE_MAX_US = -200, 250
EDGE_MIN, EDGE_MIN_PROP, EDGE_SUSPECT = 0.03, 0.03, 0.12
NB_PICKS = 50   # 20 déc. : tous les picks qui passent les filtres (plus de top 5)
MISE = 10.0
BANKROLL_DEPART = 1000.0
STATUTS_ABSENT = ("out", "doubtful", "injured reserve")


# ---------------------------------------------------------------- utilitaires

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum())


def phi(x: float) -> float:
    return 0.5 * (1 + erf(x / sqrt(2)))


def cote_en_proba(c: float) -> float:
    return -c / (-c + 100) if c < 0 else 100 / (c + 100)


def cote_en_decimal(c: float) -> float:
    return 1 + 100 / -c if c < 0 else 1 + c / 100


def proba_vers_us(p):
    if p is None or p <= 0 or p >= 1:
        return None
    d = 1 / p
    return round(-100 / (d - 1)) if d < 2 else round((d - 1) * 100)


# Audit A3 (20 déc.), confirmé par la revue externe : paris de MATCH NFL (vainqueur, écart, total) à 100 % marché,
# temporairement. 2012-2026 : poids du modèle 10/15/25 % = pire que le marché seul sur les 3 marchés
# (validation/audit_a3_nfl_marche.py sur la branche v3.1-corrections). Props NFL et autres sports : inchangés.
# 25 déc. : NBA et LNH aussi. 2 062 matchs, 13 janv. au 23 déc. 2026 : 0 % prévoit mieux que 5, 10, 15 et 25 %, dans les deux périodes.
POIDS_MODELE_MATCH = {"NFL": 0.0, "NBA": 0.0, "LNH": 0.0}


def observer_prop(b365, a_venir, match, joueur, marche, pt, g, p_plus) -> dict | None:
    """Ce qu'on note d'une prop NBA/NFL (observation, aucun effet sur les paris). None en cas de problème."""
    try:
        import compare_props
        plus = moins = None
        if b365:
            import oddspapi
            m = a_venir[(a_venir["vis"] + " @ " + a_venir["dom"]) == match]
            if not m.empty:
                ligne = None if marche == "player_anytime_td" else pt
                plus, moins = (oddspapi.cote_prop(b365, m["nom_dom"].iloc[0], m["nom_vis"].iloc[0], joueur, marche, s, ligne)
                               for s in (True, False))
        books = g.loc[g["plus"].notna() | g["moins"].notna(), "book"]
        return {"match": match, "joueur": joueur, "stat": marche, "ligne": float(pt), "n_sites": int(books.nunique()),
                "n_avis": compare_props.nb_avis(books.unique()), "p_plus": round(float(p_plus), 4),
                "bet365_plus": plus, "bet365_moins": moins}
    except Exception as err:
        print(f"[observation] {err}", flush=True)
        return None


def props_pinnacle_seul(b365, a_venir, ch_pin, vues, sj, absents, nbp, canon, connus, quand_de, tri_de, sp="NBA") -> list[dict]:
    """24 déc. : props NBA et NFL que Pinnacle et bet365 offrent à la même ligne, mais que PropLine n'a pas. Mêmes règles que les autres
    (assez de matchs, pas absent, pas de nouvelle équipe). « sans_marche » : aucune moyenne des sites, donc pas de CLV."""
    import juge
    import oddspapi
    out = []
    for _, m in a_venir.iterrows():
        match = f"{m['vis']} @ {m['dom']}"
        a_faire = [c for c in ch_pin if c[0] == match and c not in vues and c[2] in connus and c[2] not in absents]
        px = juge.prix(b365, m, canon, sp) if a_faire else {}
        for cle in a_faire:
            _, marche, k, ligne = cle
            col, mot = nbp.MARCHES[marche]
            h = sj[sj["cle"] == k].sort_values("ordre")
            hist = h.tail(nbp.NB_MATCHS)[col].dropna()
            if len(hist) < nbp.MIN_MATCHS:
                continue
            nouv = sp == "NBA" and nbp.nouvelle_equipe(h, match)
            quand, d_espn = quand_de.get(match, ("", None))
            histo = f"moyenne {hist.mean():.1f} · {int((hist > ligne).sum())}/{len(hist)} matchs au-dessus"
            for plus in (True, False):
                dec = px.get((marche, k, ligne, plus))
                cote = oddspapi._us(dec) if dec else None
                if cote is None or not -300 <= cote <= 500:
                    continue
                p = ch_pin[cle] if plus else 1 - ch_pin[cle]
                out.append({"Quand": quand, "debut_tri": tri_de.get(match, ""), "Match": match, "Marché": "Prop",
                            "Sélection": nbp.texte(connus[k], marche, plus, ligne, mot), "point": ligne, "Cote": cote, "Book": "bet365",
                            "p_marche": p, "p_bot": p, "date_espn": d_espn, "Cote mon site": cote,
                            "note_qb": "nouvelle équipe : le bot ne mise pas" if nouv else "", "nouvelle": nouv, "hist": histo,
                            "Sous-titre": f"Stat du joueur · {histo}", "type": "prop", "joueur": connus[k], "stat": marche,
                            "juge": "pinnacle", "p_ancien": None, "sans_marche": True})
    return out


def anciens_picks(cand: pd.DataFrame, top: pd.DataFrame) -> pd.DataFrame:
    """Les props NBA et NFL que l'ancienne méthode (moyenne des sites + notre modèle) aurait prises et que Pinnacle ne prend pas.
    Avec les chances et l'avantage de l'ANCIENNE méthode, pour que la mise notée soit celle qu'elle aurait faite."""
    if cand is None or cand.empty or "_ancienne_bon" not in cand:
        return pd.DataFrame()
    c = cand[cand["_ancienne_bon"]].copy()
    if top is not None and not top.empty and len(c):
        pris = set(zip(top["Match"].astype(str), top["Sélection"].astype(str)))
        c = c[[(str(m), str(x)) not in pris for m, x in zip(c["Match"], c["Sélection"])]]
    if c.empty:
        return c
    c["p_bot"], c["Edge"], c["juge"] = c["p_ancien"].astype(float), c["_edge_ancien"], "ancienne"
    return c.sort_values("Edge", ascending=False).drop_duplicates("joueur")


def poids_match(sp: str, poids: float) -> float:
    """Poids du modèle maison pour un pari de MATCH (pas les props)."""
    if sp in POIDS_MODELE_MATCH:
        return POIDS_MODELE_MATCH[sp]
    return min(1.0, poids + ui.BONUS_POIDS_EQUIPE)


def melanger(p_marche: float, p_modele: float, w: float) -> float:
    lg = lambda p: log(p / (1 - p))
    # Le modèle maison ne peut pas s'éloigner de plus de 20 points du marché (19 déc.) :
    # sinon une seule erreur (mauvaise ligne, stat bizarre) donne un faux avantage de 10 %.
    p_modele = min(p_marche + 0.2, 0.98, max(p_marche - 0.2, 0.02, p_modele))
    return 1 / (1 + exp(-((1 - w) * lg(p_marche) + w * lg(p_modele))))


def debut_saison(j: date, sp: str = "NFL") -> date:
    mois, jour = SPORTS[sp]["debut"]
    return date(j.year if j.month >= 6 else j.year - 1, mois, jour)


def lire_match(ev: dict) -> dict | None:
    comp = ev["competitions"][0]
    eqs = {c["homeAway"]: c for c in comp["competitors"]}
    if "home" not in eqs or "away" not in eqs:
        return None
    h, a = eqs["home"], eqs["away"]
    debut = datetime.fromisoformat(ev["date"].replace("Z", "+00:00")).astimezone(TZ)
    return {"id": ev["id"], "debut": debut, "date_espn": ev["date"][:10].replace("-", ""),
            "semaine": (ev.get("week") or {}).get("number"),
            "type": (ev.get("season") or {}).get("type"),
            "etat": comp["status"]["type"]["state"], "neutre": bool(comp.get("neutralSite")),
            "dom": h["team"]["abbreviation"], "vis": a["team"]["abbreviation"],
            "nom_dom": h["team"]["displayName"], "nom_vis": a["team"]["displayName"],
            "pd": int(h["score"]) if h.get("score") not in (None, "") else None,
            "pv": int(a["score"]) if a.get("score") not in (None, "") else None}


# ---------------------------------------------------------------- données (cache)

def en_parallele(fn, elements, travailleurs: int = 4) -> list:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=travailleurs) as ex:
        return list(ex.map(fn, elements))


def evenements_par_jour(d0: date, d1: date, _get_json, sp: str = "NFL") -> list[dict]:
    """ESPN refuse les plages de dates : on demande chaque journée, plusieurs à la fois."""
    jours = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    res = en_parallele(lambda j: (_get_json(f"{espn(sp)}/scoreboard", {"dates": f"{j:%Y%m%d}"}) or {}).get("events", []),
                       jours)
    return [e for lst in res for e in lst]


@st.cache_data(ttl=15 * 60, show_spinner="Chargement de la saison (rapide après la 1re fois)…")
def charger_saison(jusqua: str, sp: str, _get_json) -> pd.DataFrame:
    """Matchs terminés de la saison. Gardés dans GitHub (cache_saison_xxx.csv) : on ne redemande
    à ESPN que les journées depuis la dernière visite."""
    import memoire
    fin = date.fromisoformat(jusqua)
    debut = debut_saison(fin, sp)
    fichier = f"cache_saison_{sp.lower()}.csv"
    cache, sha = memoire.lire(fichier)
    d0 = debut
    if not cache.empty and {"id", "debut", "jour_lu"} <= set(cache.columns):
        cache["id"] = cache["id"].map(memoire.texte_id)
        cache["date_espn"] = cache["date_espn"].map(memoire.texte_id)
        cache["debut"] = pd.to_datetime(cache["debut"], utc=True).dt.tz_convert(TZ)
        cache = cache[cache["debut"].dt.date >= debut]
        if len(cache):
            d0 = max(debut, date.fromisoformat(str(cache["jour_lu"].max())) - timedelta(days=3))
    else:
        cache = pd.DataFrame()
    evs = evenements_par_jour(d0, fin, _get_json, sp)
    neuf = pd.DataFrame([m for m in (lire_match(e) for e in evs) if m])
    if not neuf.empty:
        neuf = neuf[(neuf["etat"] == "post") & (neuf["type"].isin([2, 3]))]
    df = pd.concat([cache, neuf], ignore_index=True) if not neuf.empty else cache
    if df.empty:
        return df
    df = df.drop_duplicates("id", keep="last").sort_values("debut").reset_index(drop=True)
    if cache.empty or str(cache["jour_lu"].max()) != jusqua or len(df) != len(cache):
        df["jour_lu"] = jusqua
        memoire.ecrire(fichier, df, sha)
    df["jour_lu"] = jusqua
    return df


@st.cache_data(ttl=30 * 60, show_spinner="Matchs à venir…")
def matchs_a_venir(jour: str, sp: str, _get_json) -> pd.DataFrame:
    d = date.fromisoformat(jour)
    jours = SPORTS[sp]["jours"]
    if sp == "NFL":
        # 20 déc. : dès le vendredi (rapport de blessures final), picks NFL pour la fin de semaine,
        # pour prendre les cotes plus tôt. Vendredi -> jusqu'à lundi, samedi -> lundi, dimanche -> lundi soir.
        jours = {4: 3, 5: 2, 6: 1}.get(d.weekday(), 0)
    evs = evenements_par_jour(d, d + timedelta(days=jours), _get_json, sp)
    df = pd.DataFrame([m for m in (lire_match(e) for e in evs) if m])
    if df.empty:
        return df
    df = df.drop_duplicates("id")
    return df[df["etat"] == "pre"].sort_values("debut").reset_index(drop=True)


def joueurs_cles(ids_matchs: tuple[str, ...], sp: str, _get_json) -> pd.DataFrame:
    """NFL : le quart (le plus de verges par la passe). NBA : les 3 meilleurs marqueurs. Par équipe et par match."""
    sj = module_props(sp).stats_joueurs(tuple(ids_matchs), _get_json, en_parallele)
    if sj.empty:
        return pd.DataFrame(columns=["match_id", "equipe", "joueur", "valeur"])
    col, n = ("PASS_YDS", 1) if sp == "NFL" else ("PTS", 3)
    sj = sj.dropna(subset=[col])
    out = (sj.sort_values(col, ascending=False).groupby(["match_id", "equipe"]).head(n)
           .rename(columns={col: "valeur"})[["match_id", "equipe", "joueur", "valeur"]])
    return out.reset_index(drop=True)


@st.cache_data(ttl=60 * 60, show_spinner=False)
def blessures(sp: str, _get_json) -> pd.DataFrame:
    data = _get_json(f"{espn(sp)}/injuries") or {}
    lignes = []
    for t in data.get("injuries", []):
        for i in t.get("injuries", []):
            a = i.get("athlete", {})
            det = i.get("details") or {}
            lignes.append({"equipe_nom": t.get("displayName", ""), "joueur": a.get("displayName", ""),
                           "pos": (a.get("position") or {}).get("abbreviation", ""),
                           "statut": i.get("status", ""), "blessure": det.get("type", ""),
                           "retour": det.get("returnDate")})
    return pd.DataFrame(lignes)


@st.cache_data(ttl=10 * 60, show_spinner=False)
def rapport_officiel(moment: str) -> tuple[str, str]:
    """(texte, heure) du rapport de blessures officiel de la NBA. Vide si le PDF ne répond pas. Gratuit, sans clé."""
    import raisons
    return raisons.telecharger(datetime.now(TZ))


@st.cache_data(ttl=15 * 60, show_spinner=False)
def evenements_propline(cle: str, sp: str, _get_json) -> list[dict]:
    evts = _get_json(f"{propline(sp)}/events", {"apiKey": cle}) or []
    return [{"visiteur": e.get("away_team"), "domicile": e.get("home_team"), "début": e.get("commence_time")}
            for e in evts if isinstance(e, dict)]


@parallele_.en_arriere_plan(ttl=20 * 60, texte="Cotes des books…")
def cotes(cle: str, sp: str, matchs: tuple[tuple[str, str, str, str], ...], _get_json) -> pd.DataFrame:
    evts = _get_json(f"{propline(sp)}/events", {"apiKey": cle}) or []
    import parallele
    _get_json = parallele.avance(_get_json, [
        (f"{propline(sp)}/events/{e['id']}/odds", {"apiKey": cle, "markets": "h2h,spreads,totals", "oddsFormat": "american"})
        for e in [e for vis_, dom_, nv_, nd_ in matchs for e in evts if isinstance(e, dict)
                   and norm(e.get("home_team", "")) == norm(nd_) and norm(e.get("away_team", "")) == norm(nv_)]])
    lignes = []
    for vis, dom, nom_vis, nom_dom in matchs:
        ev = next((e for e in evts if norm(e.get("home_team", "")) == norm(nom_dom)
                   and norm(e.get("away_team", "")) == norm(nom_vis)), None)
        if not ev:
            continue
        data = _get_json(f"{propline(sp)}/events/{ev['id']}/odds",
                         {"apiKey": cle, "markets": "h2h,spreads,totals", "oddsFormat": "american"}) or {}
        for bk in data.get("bookmakers", []):
            for mk in bk.get("markets", []):
                for o in mk.get("outcomes", []):
                    if o.get("price") is None:
                        continue
                    if o.get("description"):   # total d'UNE équipe (ex. 106.5 points) : pas le total du match
                        continue
                    n = norm(o.get("name", ""))
                    if mk["key"] == "totals":
                        sel = "Plus" if n == "over" else "Moins" if n == "under" else None
                    else:
                        sel = dom if n == norm(nom_dom) else vis if n == norm(nom_vis) else None
                    if sel is None or (mk["key"] != "h2h" and o.get("point") is None):
                        continue
                    lignes.append({"match": f"{vis} @ {dom}", "dom": dom, "vis": vis, "book": bk.get("key"),
                                   "marche": mk["key"], "sel": sel,
                                   "point": float(o["point"]) if o.get("point") is not None else None,
                                   "cote": o["price"]})
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------- modèle

def construire_modele(saison: pd.DataFrame, sp: str = "NFL"):
    equipes = sorted(set(saison["dom"]) | set(saison["vis"]))
    idx = {e: i for i, e in enumerate(equipes)}
    X = np.zeros((len(saison), len(equipes) + 1))
    for k, (d, v, neutre) in enumerate(zip(saison["dom"], saison["vis"], saison["neutre"])):
        X[k, idx[d]], X[k, idx[v]], X[k, -1] = 1, -1, 0 if neutre else 1
    y = (saison["pd"] - saison["pv"]).values.astype(float)
    P = np.eye(X.shape[1]) * SPORTS[sp]["lam"]
    P[-1, -1] = 0
    b = np.linalg.solve(X.T @ X + P, X.T @ y)
    sigma = float(np.std(y - X @ b)) or 13.5
    forces = dict(zip(equipes, b[:-1]))

    tot = (saison["pd"] + saison["pv"]).astype(float)
    moy_eq = tot.mean() / 2
    stats = {}
    for e in equipes:
        pour = list(saison.loc[saison["dom"] == e, "pd"]) + list(saison.loc[saison["vis"] == e, "pv"])
        contre = list(saison.loc[saison["dom"] == e, "pv"]) + list(saison.loc[saison["vis"] == e, "pd"])
        n = len(pour)
        stats[e] = ((sum(pour) + PRIOR_MATCHS * moy_eq) / ((n + PRIOR_MATCHS) * moy_eq),
                    (sum(contre) + PRIOR_MATCHS * moy_eq) / ((n + PRIOR_MATCHS) * moy_eq))
    sd_total = max(SPORTS[sp]["sd_min"], float(tot.std()) * 0.9)
    return forces, float(b[-1]), sigma, stats, moy_eq, sd_total


# ---------------------------------------------------------------- règlement

def regler(r, m):
    pd_, pv_ = m["pd"], m["pv"]
    sel = str(r["selection"])
    if r["marche"] == "Gagnant":
        if pd_ == pv_:
            return "Remboursé", 0.0
        res = 1 if (sel == m["dom"]) == (pd_ > pv_) else -1
    elif r["marche"] == "Total":
        diff = (pd_ + pv_) - float(r["point"])
        res = 0 if diff == 0 else (1 if (diff > 0) == sel.startswith("Plus") else -1)
    else:   # Écart
        eq = sel.split()[0]
        v = ((pd_ - pv_) if eq == m["dom"] else (pv_ - pd_)) + float(r["point"])
        res = 0 if v == 0 else (1 if v > 0 else -1)
    if res == 1:
        return "Gagné", round(float(r["mise"]) * (cote_en_decimal(float(r["cote"])) - 1), 2)
    if res == 0:
        return "Remboursé", 0.0
    return "Perdu", -float(r["mise"])


def module_props(sp: str):
    if sp == "NBA":
        import nba_props as m
    else:
        import nfl_props as m
    return m


def regler_prop(r, lignes_box: list[dict], nbp=None):
    """Règle un prop avec la feuille de match. None si la feuille n'est pas encore là."""
    if nbp is None:
        import nba_props as nbp
    if not lignes_box:
        return None
    col = nbp.MARCHES.get(str(r.get("stat")), ("PTS", ""))[0]
    j = next((l for l in lignes_box if nbp.norm(l["joueur"]) == nbp.norm(str(r.get("joueur")))), None)
    if j is None or j.get(col) is None:
        return "Remboursé", 0.0          # joueur pas joué : les books annulent le pari
    diff = j[col] - float(r["point"])
    sel = str(r["selection"])
    plus = not (" moins de " in sel or "ne marque pas" in sel)
    res = 0 if diff == 0 else (1 if (diff > 0) == plus else -1)
    if res == 1:
        return "Gagné", round(float(r["mise"]) * (cote_en_decimal(float(r["cote"])) - 1), 2)
    if res == 0:
        return "Remboursé", 0.0
    return "Perdu", -float(r["mise"])


# ---------------------------------------------------------------- page

def page(cle: str, get_json, gh_lire, gh_ecrire, secret, sp: str = "NFL"):
    import memoire
    memoire.brancher(gh_lire, gh_ecrire)
    cfg = SPORTS[sp]
    ico, FICHIER_BANKROLL, PEN = cfg["icone"], cfg["fichier"], cfg["penalite"]
    aujourdhui = datetime.now(TZ).date()
    reglages = st.expander("⚙️ Réglages")
    with reglages:
        poids = st.slider(f"Poids de ton modèle ({sp})", 0.0, 1.0, 0.15, 0.05, key=f"poids_{sp}",
                          help="Sert seulement à l'ancienne méthode des props (suivi). Paris de match : 100 % marché.")
        avec_props = sp in ("NBA", "NFL") and st.toggle(f"Player props ({module_props(sp).LIBELLE})", value=True,
                                                        key=f"props_{sp}", help="Utilise plus de requêtes PropLine.")
        st.caption("Les cotes se mettent à jour toutes seules aux 15 minutes.")
        if st.button("Mettre les cotes à jour maintenant", key=f"maj_{sp}"):
            for f in (cotes, matchs_a_venir, blessures, evenements_propline):
                f.clear()
            if sp in ("NBA", "NFL"):
                module_props(sp).cotes_props.clear()
            st.rerun()

    ui.etape("saison")
    saison = charger_saison(aujourdhui.isoformat(), sp, get_json)
    if saison.empty:
        st.error(f"Impossible de charger la saison {sp} depuis ESPN. Réessaie plus tard.")
        return
    forces, adv, sigma, stats, moy_eq, sd_total = construire_modele(saison, sp)
    import saison_joueurs
    if sp == "NFL":   # efficacité par jeu (EPA, nflverse) : moitié de la force des équipes
        forces = saison_joueurs.forces_nfl_epa(forces, aujourdhui)
    _bbr = saison_joueurs.nba(aujourdhui) if sp == "NBA" else {}
    ui.etape("à venir")
    a_venir = matchs_a_venir(aujourdhui.isoformat(), sp, get_json)

    # Quart habituel = celui qui a lancé le plus de passes lors des 3 derniers matchs de l'équipe
    derniers = set()
    for e in set(a_venir["dom"]) | set(a_venir["vis"]) if not a_venir.empty else set():
        derniers |= set(saison[(saison["dom"] == e) | (saison["vis"] == e)].tail(3)["id"])
    ui.etape("joueurs clés")
    qbs = joueurs_cles(tuple(sorted(derniers)), sp, get_json)
    ui.etape("blessés")
    bl = blessures(sp, get_json)
    nom_vers_abbr = {}
    for _, m in pd.concat([saison, a_venir]).iterrows():
        nom_vers_abbr[norm(m["nom_dom"])] = m["dom"]
        nom_vers_abbr[norm(m["nom_vis"])] = m["vis"]
    if not bl.empty:
        bl["equipe"] = bl["equipe_nom"].map(lambda n: nom_vers_abbr.get(norm(n)))
    ch_pin = {}

    def info_qb(eq):
        """(joueur(s) clé(s), statuts, pénalité en points)"""
        q = qbs[qbs["equipe"] == eq] if not qbs.empty else qbs
        if q.empty:
            return None, "", 0.0
        noms = list(q.groupby("joueur")["valeur"].mean().sort_values(ascending=False).index[:cfg["nb_cles"]])
        statuts, pen = [], 0.0
        for nom in noms:
            if not bl.empty:
                b = bl[(bl["equipe"] == eq) & (bl["joueur"].map(norm) == norm(nom))]
                if not b.empty:
                    stt = b["statut"].iloc[0]
                    statuts.append(f"{nom} : {stt}")
                    if stt.lower() in STATUTS_ABSENT:
                        pen += PEN
        # NBA (20 déc.) : TOUS les absents comptent, selon leur importance (Basketball-Reference)
        if sp == "NBA" and _bbr and not bl.empty:
            absents = [j for j, stt in zip(bl.loc[bl["equipe"] == eq, "joueur"], bl.loc[bl["equipe"] == eq, "statut"])
                       if str(stt).lower() in STATUTS_ABSENT]
            n_eq = int(((saison["dom"] == eq) | (saison["vis"] == eq)).sum())
            pen, notes = saison_joueurs.penalite_nba(absents, _bbr, n_eq)
            statuts = notes or statuts
        return ", ".join(noms), " · ".join(statuts), pen

    # ---- candidats
    ui.etape("cotes")
    cts = cotes(cle, sp, tuple((m["vis"], m["dom"], m["nom_vis"], m["nom_dom"]) for _, m in a_venir.iterrows()),
                get_json) if not a_venir.empty else pd.DataFrame()
    cts = ui.nettoyer_cotes(cts, ["match", "marche", "sel", "point"])
    with reglages:
        mon_site = st.session_state["choisir_mon_site"](list(cts["book"]) if not cts.empty else [], f"site_{sp}")
    jouable = st.session_state["jouable"]
    # Vraies cotes bet365 « gagnant du match » (OddsPapi), si la clé est dans les Secrets
    try:
        import oddspapi
        _futurs = [d for d in a_venir["debut"] if d > datetime.now(TZ)] if not a_venir.empty else []
        _prochain = min(_futurs) if _futurs else None        # match de 15 h 10 ou avant = lecture environ 1 h 15 avant
        _b365 = oddspapi.gagnants(secret("ODDSPAPI_KEY"), sp, prochain=_prochain) \
            if mon_site and "bet365" in str(mon_site).lower() and not a_venir.empty else []
    except Exception:
        _b365 = []
    # Cotes Pinnacle (le site le plus précis) : servent à mieux estimer la vraie probabilité du marché
    try:
        _pin = oddspapi.gagnants(secret("ODDSPAPI_KEY"), sp, "pinnacle", prochain=_prochain) if _b365 else []
    except Exception:
        _pin = []
    candidats, lignes_matchs = [], []
    for _, m in a_venir.iterrows():
        dom, vis = m["dom"], m["vis"]
        match = f"{vis} @ {dom}"
        if dom not in forces or vis not in forces:
            continue
        qd, sd_, pen_d = info_qb(dom)
        qv, sv_, pen_v = info_qb(vis)
        marge = forces[dom] - forces[vis] + (0 if m["neutre"] else adv) - pen_d + pen_v
        att_d, def_d = stats[dom]
        att_v, def_v = stats[vis]
        total_att = moy_eq * (att_d * def_v + att_v * def_d) - 0.5 * (pen_d + pen_v)
        quand = m["debut"].strftime("%a %d %H:%M")
        note_qb = " · ".join(x for x in (sd_, sv_) if x)
        lignes_matchs.append({"Quand": quand, "Match": match, f"{cfg['cle']} {vis}": qv or "?",
                              f"{cfg['cle']} {dom}": qd or "?",
                              "Écart prévu (dom.)": round(marge, 1), "Total prévu": round(total_att, 1),
                              "Note": note_qb})
        c = cts[cts["match"] == match] if not cts.empty else pd.DataFrame()
        if c.empty:
            continue
        principale = ui.ligne_principale(c[c["marche"] != "h2h"], dom) if (c["marche"] != "h2h").any() else {}
        for (marche, pa), gp in c.assign(pa=ui.cle_ligne(c.fillna({"point": 0}), dom)).groupby(["marche", "pa"]):
            sels = sorted(gp["sel"].unique())
            if len(sels) != 2:
                continue
            if marche != "h2h" and principale.get(marche) != pa:
                continue                # ligne alternative ou total d'équipe : on ne garde que la ligne principale
            # garde-fou : une ligne loin du match complet = total d'équipe ou de demie, pas comparable
            if marche == "totals" and abs(pa - total_att) > 0.2 * total_att:
                continue
            if marche == "spreads" and abs(abs(pa) - abs(marge)) > max(10.0, 0.6 * abs(marge)):
                continue
            pm = {x: [] for x in sels}
            for _, gb in gp.groupby("book"):
                if gb["sel"].nunique() != 2:
                    continue
                imp = {x: cote_en_proba(gb[gb["sel"] == x]["cote"].iloc[0]) for x in sels}
                for x in sels:
                    pm[x].append(imp[x] / sum(imp.values()))
            for x in sels:
                if not pm[x]:
                    continue
                gs = gp[gp["sel"] == x]
                best = gs.loc[gs["cote"].apply(cote_en_decimal).idxmax()]
                chez_moi = gs[(gs["book"] == mon_site) & (gs["point"] == best["point"])] if mon_site else gs.iloc[0:0]
                if marche == "h2h" and mon_site:
                    chez_moi = gs[gs["book"] == mon_site]
                if marche == "h2h":
                    p_dom = phi(marge / sigma)
                    p_mod, etq, txt, pt = (p_dom if x == dom else 1 - p_dom), "Gagnant", x, None
                elif marche == "spreads":
                    pt = float(best["point"])
                    m_eq = marge if x == dom else -marge
                    p_mod, etq, txt = phi((m_eq + pt) / sigma), "Écart", f"{x} {pt:+g}"
                else:
                    pt = pa
                    p_plus = 1 - phi((pa - total_att) / sd_total)
                    p_mod, etq, txt = (p_plus if x == "Plus" else 1 - p_plus), "Total", f"{x} de {pa:g}"
                p_m = float(np.mean(pm[x]))
                if _pin and marche in ("h2h", "totals"):
                    p_m = oddspapi.avec_pinnacle(p_m, oddspapi.proba_pinnacle(
                        _pin, marche, m["nom_dom"], m["nom_vis"], (x == dom) if marche == "h2h" else (x == "Plus"), pa))
                c_site = int(chez_moi["cote"].iloc[0]) if not chez_moi.empty else None
                if _b365:     # 1) vraie cote bet365 (OddsPapi) ; 2) sinon PropLine ; 3) sinon cote estimée
                    c_op = None
                    if marche == "h2h":
                        c_op = oddspapi.cote_bet365(_b365, m["nom_dom"] if x == dom else m["nom_vis"],
                                                    m["nom_vis"] if x == dom else m["nom_dom"])
                    elif marche == "totals":
                        c_op = oddspapi.cote_total(_b365, m["nom_dom"], m["nom_vis"], x == "Plus", pa)
                    elif marche == "spreads":
                        c_op = oddspapi.cote_ecart(_b365, m["nom_dom"], m["nom_vis"], x == dom, pt)
                    c_site = c_op if c_op is not None else c_site
                candidats.append({"Quand": quand, "debut_tri": m["debut"].isoformat(), "Match": match, "Marché": etq, "Sélection": txt, "point": pt,
                                  "Cote": int(best["cote"]), "Book": best["book"], "p_marche": p_m,
                                  "p_bot": melanger(p_m, p_mod, poids_match(sp, poids)),
                                  "date_espn": m["date_espn"],
                                  "Cote mon site": c_site,
                                  "note_qb": note_qb, "type": "équipe", "joueur": None, "stat": None})

    # 1er janv. (demande de Jérémy) : basket, le rapport officiel de la NBA s'ajoute à ESPN. Absent = pas de pari ; incertain = pas de
    # pari tant que ce n'est pas clair (suivi à part). Une erreur ici ne change rien : on garde ESPN, comme avant.
    incertains, _statuts, _prof, _rapport = set(), {}, {}, ""
    import raisons
    import simple
    if sp == "NBA" and not a_venir.empty:
        try:
            _prof = raisons.profils(gh_lire("cache_joueurs_nba.csv")[0], saison)
            _noms_eq = {**dict(zip(a_venir["dom"], a_venir["nom_dom"])), **dict(zip(a_venir["vis"], a_venir["nom_vis"]))}
            _texte, _rapport = rapport_officiel(f"{datetime.now(TZ):%Y-%m-%d %H} {datetime.now(TZ).minute // 10}")
            _statuts = raisons.statuts(bl, _texte, _rapport, [p["nom"] for p in _prof.values()], _noms_eq,
                                       {k: p["equipe"] for k, p in _prof.items()}, aujourdhui)
            incertains = {k for k, s in _statuts.items() if s["statut"] == "incertain"}
        except Exception as err:
            print(f"[raisons] {type(err).__name__} : {err}", flush=True)
            incertains, _statuts = set(), {}

    def calculer(candidats):
        cand = ui.sur_mon_site(pd.DataFrame(candidats), mon_site)
        top = pd.DataFrame()
        if not cand.empty:
            cand["Edge"] = cand["p_bot"] * cand["Cote"].apply(cote_en_decimal) - 1
            cand["edge_min"] = ui.seuils_edge(cand, np.where(cand["type"] == "prop", EDGE_MIN_PROP, EDGE_MIN))
            cand["Cote min."] = [proba_vers_us(min(0.999, p / (1 + ui.seuil_affiche(e)))) for p, e in zip(cand["p_bot"], cand["edge_min"])]
            cand["Note"] = [(("edge trop beau, revérifier la cote" if e > EDGE_SUSPECT else "") +
                             (" · " + n if n else "")).strip(" ·") for e, n in zip(cand["Edge"], cand["note_qb"])]
            cand["Jouable"] = [jouable(c, mn) for c, mn in zip(cand["Cote mon site"], cand["Cote min."])]
            # 20 déc. : un pari pris n'est plus retiré. En NBA, un pari de MATCH attend le rapport de blessures
            # du jour du match (déposé entre 11 h et 13 h, heure locale de l'équipe) : pas avant 16 h (heure de l'Est),
            # sauf à 2 h ou moins du match. Les props peuvent partir tôt : joueur absent = pari remboursé.
            _now = datetime.now(TZ)
            def _attend(r):
                if sp != "NBA" or r.get("type") != "équipe" or _now.hour >= 16:
                    return False
                try:
                    return (datetime.fromisoformat(str(r.get("debut_tri"))) - _now).total_seconds() > 2 * 3600
                except (ValueError, TypeError):
                    return False
            attente = cand.apply(_attend, axis=1).astype(bool)
            cand["lu_bet365"] = oddspapi.lu_le(_b365) if _b365 else None
            _vieille = ui.cote_perimee(cand, oddspapi.age_min(_b365) if _b365 else None)   # jamais de mise
            attente = attente | _vieille
            # 23 déc. : joueur NBA qui vient de changer d'équipe = pas de mise, seulement un suivi (groupe à part)
            nouv = cand["nouvelle"].eq(True) if "nouvelle" in cand else pd.Series(False, index=cand.index)
            # 24 déc. : props NBA et NFL, Pinnacle décide. Sans prix Pinnacle lu en même temps que bet365 = pas de mise
            sans_juge = (cand["type"] == "prop") & cand["juge"].ne("pinnacle") if "juge" in cand else pd.Series(False, index=cand.index)
            cand["_sans_juge"] = sans_juge
            cand.loc[sans_juge, "Note"] = [("pas de mise : Pinnacle n'a pas cette ligne, ou ce n'est pas le bon moment (de 7 h à 1 h avant le match)"
                                            if sp == "NFL" else "pas de mise : Pinnacle n'a pas cette ligne, ou il est trop tard (le bot mise vers 14 h)") + (" · " + n if n else "")
                                           for n in cand.loc[sans_juge, "Note"]]
            inc = (cand["type"] == "prop") & cand["joueur"].map(lambda j: raisons.cle(j) in incertains) if incertains else pd.Series(False, index=cand.index)
            cand["_exclu"] = attente | nouv | sans_juge | inc
            passe = ((cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["Edge"] >= cand["edge_min"])
                     & (cand["Edge"] <= EDGE_SUSPECT) & ~attente & ~sans_juge)   # « trop beau » = probablement une erreur
            if "p_ancien" in cand:             # ce que l'ancienne méthode aurait misé : suivi à part, pour comparer
                cand["_edge_ancien"] = pd.to_numeric(cand["p_ancien"], errors="coerce") * cand["Cote"].apply(cote_en_decimal) - 1
                cand["_ancienne_bon"] = ((cand["type"] == "prop") & (cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US)
                                         & (cand["_edge_ancien"] >= cand["edge_min"]) & (cand["_edge_ancien"] <= EDGE_SUSPECT)
                                         & ~attente & ~nouv)
            cand["_nouvelle_bon"] = passe & nouv & ~inc
            cand["_incertain_bon"] = passe & inc
            ok = cand[passe & ~nouv & ~inc]
            # 25 déc. : les paris de match sont suivis, jamais misés ; sans mise, pas besoin d'attendre le rapport de blessures
            ok = ui.separer_matchs(cand, ok, cand[(cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["Edge"] >= cand["edge_min"])
                                                  & (cand["Edge"] <= EDGE_SUSPECT) & ~_vieille])
            top = ok.sort_values("Edge", ascending=False).drop_duplicates("joueur").head(NB_PICKS)
            top = ui.appliquer_pause(top, sp)
        return cand, top

    # Aperçu rapide : les picks des matchs s'affichent pendant que les props des joueurs se chargent
    apercu = st.empty()
    if avec_props and not a_venir.empty:
        _, top0 = calculer(candidats)
        with apercu.container():
            st.caption("⏳ Props des joueurs en chargement…")
            if not top0.empty:
                ui.cartes(top0, mon_site, "Quand", ico)

    # ---- player props (NBA, NFL)
    lignes_props = []
    props_lues = {}         # 24 déc. : noms ESPN des joueurs et absents, pour l'onglet « Bonnes chances »
    obs_props = []          # 22 déc. : observation (nombre d'avis, vraies cotes bet365 des deux côtés)
    if avec_props and not a_venir.empty:
        nbp = module_props(sp)
        eqs = set(a_venir["dom"]) | set(a_venir["vis"])
        recents = set()
        for e in eqs:
            recents |= set(saison[(saison["dom"] == e) | (saison["vis"] == e)].tail(nbp.NB_MATCHS)["id"])
        ids = [i for i in saison["id"] if i in recents]
        ui.etape("stats props")
        sj = nbp.stats_joueurs(tuple(ids), get_json, en_parallele)
        ui.etape("cotes props")
        cp = nbp.cotes_props(cle, tuple((m["vis"], m["dom"], m["nom_vis"], m["nom_dom"]) for _, m in a_venir.iterrows()),
                             get_json)
        if not cp.empty:
            # même joueur écrit autrement selon le site (« naji marshall » / « Naji Marshall ») : un seul nom
            _formes = cp.groupby(cp["joueur"].map(nbp.norm))["joueur"].agg(
                lambda s: max(s, key=lambda x: (sum(ch.isupper() for ch in str(x)) > 0, list(s).count(x))))
            cp["joueur"] = cp["joueur"].map(lambda j: _formes.get(nbp.norm(j), j))
        cp = ui.nettoyer_cotes(cp, ["match", "marche", "joueur", "point"], cols=("plus", "moins"))
        absents = set()
        if not bl.empty:
            absents = {nbp.norm(j) for j, stt in zip(bl["joueur"], bl["statut"]) if str(stt).lower() in STATUTS_ABSENT}
        if _rapport and _statuts:       # rapport officiel lu : il passe avant ESPN
            absents = {nbp.norm(s["nom"]) for s in _statuts.values() if s["statut"] == "absent"}
        quand_de = {f"{m['vis']} @ {m['dom']}": (m["debut"].strftime("%a %d %H:%M"), m["date_espn"])
                    for _, m in a_venir.iterrows()}
        tri_de = {f"{m['vis']} @ {m['dom']}": m["debut"].isoformat() for _, m in a_venir.iterrows()}
        # Saison complète des joueurs (NBA : Basketball-Reference ; NFL : nflverse), en plus des derniers matchs
        try:
            import saison_joueurs
            _sjs = saison_joueurs.nfl(aujourdhui) if sp == "NFL" else saison_joueurs.nba(aujourdhui)
        except Exception as err:
            print(f"[saison joueurs] {err}", flush=True)
            _sjs = {}
        if not sj.empty and not cp.empty:
            sj["cle"] = sj["joueur"].map(nbp.norm)
            props_lues = {"connus": dict(zip(sj["cle"], sj["joueur"])), "absents": absents}
            principales = ui.lignes_principales_props(cp)
            import juge
            _par_pin = sp in juge.SPORTS_JUGES
            if _par_pin:               # 24 déc. : Pinnacle décide des props NBA et NFL (voir juge.py)
                canon = juge.nom_commun(props_lues["connus"], nbp.norm)
                ch_pin = juge.chances(_pin, a_venir, canon, sp)
                _now = datetime.now(TZ)
                juge_pret = {f"{m['vis']} @ {m['dom']}" for _, m in a_venir.iterrows() if juge.a_temps(m["debut"], _now, sp)} \
                    if juge.lues_ensemble(_b365, _pin, _now) else set()          # les matchs où Pinnacle peut décider
            vues_pin = set()
            for (match, marche, joueur, pt), g in cp.groupby(["match", "marche", "joueur", "point"]):
                _principale = (match, marche, joueur, pt) in principales
                cle_pin = (match, marche, canon(joueur), float(pt)) if _par_pin else None
                p_pin = ch_pin.get(cle_pin) if _par_pin else None
                if not _principale and (p_pin is None or g.dropna(subset=["plus", "moins"]).empty):
                    continue                # ligne alternative : on ne garde que la ligne principale du joueur (et celle de Pinnacle)
                col, mot = nbp.MARCHES[marche]
                if nbp.norm(joueur) in absents:
                    continue
                hist = sj[sj["cle"] == nbp.norm(joueur)].sort_values("ordre").tail(nbp.NB_MATCHS)[col].dropna()
                if len(hist) < nbp.MIN_MATCHS:
                    continue
                _nouv = sp == "NBA" and nbp.nouvelle_equipe(sj[sj["cle"] == nbp.norm(joueur)], match)
                _vals = saison_joueurs.valeurs(sp, _sjs, joueur, col, list(hist)) if _sjs else list(hist)
                p_plus_mod, moy = nbp.proba_plus(_vals, pt, marche)
                deux = g.dropna(subset=["plus", "moins"])
                cotes_cote = [("plus", True), ("moins", False)]
                if not deux.empty:
                    p_plus_m = float(np.mean([cote_en_proba(a) / (cote_en_proba(a) + cote_en_proba(b))
                                              for a, b in zip(deux["plus"], deux["moins"])]))
                elif g["plus"].notna().any():   # un seul côté offert (ex. touché) : marge estimée à 7 %
                    p_plus_m = float(np.mean([cote_en_proba(a) for a in g["plus"].dropna()])) / 1.08
                    cotes_cote = [("plus", True)]
                else:
                    continue
                if _principale:
                    obs_props.append(observer_prop(_b365, a_venir, match, joueur, marche, pt, g, p_plus_m))
                vues_pin.add(cle_pin)
                au_dessus = int((hist > pt).sum())
                quand, d_espn = quand_de.get(match, ("", None))
                for cote_col, est_plus in cotes_cote:
                    p_mod = p_plus_mod if est_plus else 1 - p_plus_mod
                    p_m = p_plus_m if est_plus else 1 - p_plus_m
                    gs = g.dropna(subset=[cote_col])
                    if gs.empty:
                        continue
                    best = gs.loc[gs[cote_col].apply(cote_en_decimal).idxmax()]
                    # garde-fou : une prop à plus de +500 ou moins de -300, c'est presque toujours une ligne
                    # alternative ou une erreur de site (ex. « plus de 0.5 verge » à +351)
                    if not -300 <= int(best[cote_col]) <= 500:
                        continue
                    chez_moi = gs[gs["book"] == mon_site] if mon_site else gs.iloc[0:0]
                    _c_op = None
                    if _b365:     # vraie cote bet365 de la prop (OddsPapi), si bet365 a la même ligne
                        _m_ = a_venir[(a_venir["vis"] + " @ " + a_venir["dom"]) == match]
                        if not _m_.empty:
                            _c_op = oddspapi.cote_prop(_b365, _m_["nom_dom"].iloc[0], _m_["nom_vis"].iloc[0], joueur,
                                                       marche, est_plus, None if marche == "player_anytime_td" else pt)
                    # props : le calcul maison est trop sûr de lui (des centaines de props → les « meilleures »
                    # sont surtout du bruit). Il ne peut pas s'éloigner de plus de 20 points du marché.
                    p_bot = melanger(p_m, min(p_m + 0.2, 0.95, max(p_m - 0.2, 0.05, p_mod)), poids)
                    _juge = {}
                    if _par_pin:
                        _juge = {"juge": "", "p_ancien": p_bot if _principale else None, "sans_marche": False}
                        if match in juge_pret and p_pin is not None:
                            p_bot, _juge["juge"] = (p_pin if est_plus else 1 - p_pin), "pinnacle"
                    candidats.append({"Quand": quand, "debut_tri": tri_de.get(match, ""), "Match": match, "Marché": "Prop",
                                      "Sélection": nbp.texte(joueur, marche, est_plus, pt, mot), "point": pt,
                                      "Cote": int(best[cote_col]), "Book": best["book"], "p_marche": p_m,
                                      "p_bot": p_bot, "date_espn": d_espn,
                                      "Cote mon site": _c_op if _c_op is not None else (
                                          int(chez_moi[cote_col].iloc[0]) if not chez_moi.empty else None),
                                      "note_qb": "nouvelle équipe : le bot ne mise pas" if _nouv else "", "nouvelle": _nouv,
                                      "hist": f"moyenne {moy:.1f} · {au_dessus}/{len(hist)} matchs au-dessus",
                                      "Sous-titre": f"Stat du joueur · moyenne {moy:.1f} · {au_dessus}/{len(hist)} matchs au-dessus",
                                      "type": "prop", "joueur": joueur, "stat": marche, **_juge})
            if _par_pin and juge_pret:
                candidats += props_pinnacle_seul(_b365, a_venir, {c: p for c, p in ch_pin.items() if c[0] in juge_pret}, vues_pin, sj, absents, nbp, canon, props_lues["connus"], quand_de, tri_de, sp)

    ui.etape("calcul")
    cand, top = calculer(candidats)
    apercu.empty()

    # 1er janv. : quatre onglets. Tout le reste est dans « Plus » et continue de rouler (le robot note la même chose qu'avant).
    _t_paris, t_res, t_bless, _t_plus = st.tabs(["Paris", "Résultats", "Blessés", "Plus"])
    with _t_paris:
        t_top, z_suivis = st.container(), st.container()
    with _t_plus:
        onglets = list(st.tabs(["📋 Matchs", "Bankroll", "👀 Tous les suivis", "Forces"] + (["🎯 Bonnes chances", "Props"] if avec_props else [])))
    t_matchs, t_bank, t_suivis, t_forces = onglets[:4]
    t_bonnes = onglets[4] if avec_props else None
    cols = ["Quand", "Match", "Marché", "Sélection", "Cote", "Book", "Cote mon site", "Jouable",
            "p_marche", "p_bot", "Edge", "Cote min.", "Note"]
    fmt = {"Marché %": "{:.1%}", "Bot %": "{:.1%}", "Edge": "{:+.1%}"}
    ren = {"p_marche": "Marché %", "p_bot": "Bot %", "Cote mon site": f"Cote {mon_site or 'mon site'}"}

    with t_top:
        st.markdown("#### 🤖 Paris du bot")
        ui.bandeau("Chaque pari avec ses raisons. Cote sous le minimum : on passe. Joueur incertain : le bot attend." if sp == "NBA" else (f"Matchs des {cfg['jours']} prochains jours." if cfg['jours'] else "Matchs d'aujourd'hui.") + f" Vert ✅ = joue-le · Rouge ❌ = passe ton tour. "
                   f"Vérifie que les {cfg['cle_txt']}s jouent avant de miser.")
        zone_bot = st.container()          # basket : cartes avec les raisons, dessinées après la bankroll
        if sp == "NBA":
            pass
        elif cand.empty:
            ui.cartes_differees(pd.DataFrame(), mon_site, "Quand", ico)   # paris déjà pris par le robot
            ui.vide("Pas encore de cotes", "PropLine n'a pas de cotes pour les prochains matchs.")
            with st.expander("Diagnostic des cotes"):
                evts = evenements_propline(cle, sp, get_json)
                st.write(f"Matchs {sp} à venir (ESPN) : {len(a_venir)}")
                st.write(f"Événements {sp} chez PropLine : {len(evts)}")
                if evts:
                    st.write(pd.DataFrame(evts[:15]))
        elif top.empty:
            ui.cartes_differees(top, mon_site, "Quand", ico)   # tes picks encore en jeu, s'il y en a
            ui.vide("Aucun nouveau pari", "Aucun pari ne passe les règles en ce moment.")
        else:
            ui.cartes_differees(top, mon_site, "Quand", ico)
            st.caption(f"Vérifie que les {cfg['cle_txt']}s jouent avant de miser.")
        ui.heure_analyse(TZ)

    with t_matchs:
        _v = lambda x, s="": format(x, s + ".1f").replace(".", ",")
        _ent = {l["Match"]: (f"📐 Écart prévu (dom.) : {_v(l['Écart prévu (dom.)'], '+')} · total prévu : {_v(l['Total prévu'])}"
                             + (f" · {l['Note']}" if l.get("Note") else ""))
                for l in lignes_matchs}
        ui.onglet_matchs(cand, top, _ent, {l["Match"]: l["Quand"] for l in lignes_matchs},
                         gh_lire, gh_ecrire, f"matchs_{sp.lower()}.csv", aujourdhui.isoformat())
        if lignes_matchs:
            with st.expander("Tous les matchs (écart et total prévus)"):
                st.dataframe(pd.DataFrame(lignes_matchs), hide_index=True, width="stretch")
            st.caption("Écart prévu : positif = l'équipe à domicile est favorite. "
                       f"{cfg['cle_txt'].capitalize()} absent(e) : -{PEN:g} points (estimation).")
        else:
            st.info(f"Aucun match {sp} dans les {cfg['jours']} prochains jours." if cfg['jours'] else f"Aucun match {sp} à venir aujourd'hui.")

    ui.etape("bankroll")
    with t_bank:
        bk, sha = gh_lire(FICHIER_BANKROLL)
        if bk.empty:
            bk = pd.DataFrame(columns=["date", "date_espn", "match", "marche", "selection", "point",
                                       "cote", "mise", "statut", "gain"])
        for c_ in ("joueur", "stat", "date_espn", "marche", "point", "cote_matin"):
            if c_ not in bk:
                bk[c_] = None
        bk = bk.astype({"gain": float, "mise": float, "statut": str, "selection": str, "match": str})
        bk["date"] = bk["date"].astype(str)
        change = False
        # La colonne « date » = le jour du MATCH (avant : le jour de l'analyse, donc des matchs
        # du lendemain affichés au 18 déc.). On corrige aussi les anciennes lignes.
        jour_du_match = {f"{m['vis']} @ {m['dom']}|{m['date_espn']}": m["debut"].date().isoformat()
                         for df_ in (saison, a_venir) if not df_.empty for _, m in df_.iterrows()}
        if len(bk):
            vrais = [jour_du_match.get(f"{r['match']}|{memoire.texte_id(r['date_espn'])}", r["date"]) for _, r in bk.iterrows()]
            if list(bk["date"]) != vrais:
                bk["date"] = vrais
                change = True
        if True:
            # la liste ESPN est gardée 30 min : on vérifie aussi l'heure de début (un match commencé est figé)
            maintenant_ = datetime.now(TZ)
            pas_commences = {(f"{m['vis']} @ {m['dom']}", str(m["date_espn"])) for _, m in a_venir.iterrows()
                             if m["debut"] > maintenant_}
            def _lignes(df_):
                return [{"date": str(r.get("debut_tri") or aujourdhui.isoformat())[:10], "date_espn": r["date_espn"], "match": r["Match"],
                         "marche": r["Marché"], "selection": r["Sélection"], "point": r["point"],
                         "cote": r["Cote"], "mise": ui.unites_de(r) * ui.VALEUR_UNITE, "statut": "En attente", "gain": 0.0,
                         "joueur": r.get("joueur"), "stat": r.get("stat"), **ui.champs_suivi(r)}
                        for _, r in df_.iterrows()] if df_ is not None and not df_.empty else []
            nouveaux = _lignes(top.sort_values("Edge", ascending=False) if len(top) else top)   # meilleurs d'abord
            _modif = lambda r: (r["match"], str(r["date_espn"])) in pas_commences
            # nouvelle analyse : les picks des matchs pas encore commencés sont refaits (quart confirmé, cotes, etc.)
            if not cts.empty:   # sans cotes (PropLine en panne), on ne retire rien
                bk, _c = ui.remplacer_picks(bk, nouveaux, _modif, fichier=FICHIER_BANKROLL,
                                            maintien=ui.a_maintenir(cand, EDGE_MIN))
                change = change or _c
            ui.noter_analyse(sp, cand, top, gh_lire, gh_ecrire)    # 22 déc. : lignes regardées à ce passage
            import compare_props
            compare_props.noter_observation(sp, [o for o in obs_props if o], aujourdhui.isoformat(),
                                            datetime.now(TZ).strftime("%H:%M"), gh_lire, gh_ecrire)
            _aur = ui.auraient_ete_mises(cand, top, COTE_MIN_US, COTE_MAX_US, EDGE_SUSPECT)
            _nouv = (cand[cand["_nouvelle_bon"]].sort_values("Edge", ascending=False).drop_duplicates("joueur")
                     if "_nouvelle_bon" in cand else pd.DataFrame())
            _anc = anciens_picks(cand, top)          # 24 déc. : l'ancienne méthode des props continue, en suivi seulement
            _inc = (cand[cand["_incertain_bon"]].sort_values("Edge", ascending=False).drop_duplicates("joueur")
                    if "_incertain_bon" in cand else pd.DataFrame())          # 1er janv. : joueurs incertains, en suivi seulement
            _mat = ui.matchs_suivis(cand)            # 25 déc. : paris de match, en suivi seulement
            _juges = cand[~cand["_sans_juge"]] if "_sans_juge" in cand else cand
            bk, _ch = ui.ajouter_suivis(bk, _lignes(ui.paris_proches(_juges, pd.concat([top, _aur, _nouv, _anc, _mat, _inc]), EDGE_SUSPECT)),
                                        _modif, auraient=_lignes(_aur), nouvelles=_lignes(_nouv), anciennes=_lignes(_anc),
                                        matchs=_lignes(_mat), incertains=_lignes(_inc))
            change = change or _ch
            # 22 déc. : chances du marché avant le match (CLV). Une ligne que seul Pinnacle a n'est pas relue plus tard : pas de CLV
            _suivies = cand[cand["sans_marche"].ne(True)] if "sans_marche" in cand else cand
            bk, _ch = ui.noter_fermeture(bk, _suivies, _modif)
            change = change or _ch
        termines = {f"{m['vis']} @ {m['dom']}|{m['date_espn']}": m for _, m in saison.iterrows()}
        for i, r in bk[bk["statut"].isin(["En attente", "Suivi"])].iterrows():
            m = termines.get(f"{r['match']}|{memoire.texte_id(r['date_espn'])}")
            if m is not None:
                if str(r.get("marche")) == "Prop":
                    nbp = module_props(sp)
                    res = regler_prop(r, nbp.boxscore(m["id"], get_json), nbp)
                    if res is None:
                        continue
                    bk.at[i, "statut"], bk.at[i, "gain"] = ui.statut_regle(r["statut"], res[0]), res[1]
                else:
                    st_, gn_ = regler(r, m)
                    bk.at[i, "statut"], bk.at[i, "gain"] = ui.statut_regle(r["statut"], st_), gn_
                change = True
        if secret("GITHUB_TOKEN") is None:
            st.warning("Bankroll non sauvegardée : ajoute GITHUB_TOKEN et GITHUB_REPO dans les Secrets.")
        elif change:
            gh_ecrire(FICHIER_BANKROLL, bk, sha)
        _pq = {}
        if sp == "NBA":
            try:
                _pin_de = {(m_, raisons.cle(props_lues.get("connus", {}).get(j_, j_)), s_, float(l_)): p_ for (m_, s_, j_, l_), p_ in ch_pin.items()}
                _tab = raisons.tableau(bk, aujourdhui, _prof, _statuts, _pin_de, datetime.now(TZ))
                raisons.noter(gh_lire, gh_ecrire, _tab)
                _pq = raisons.index(gh_lire(raisons.FICHIER)[0], _tab)
            except Exception as err:
                print(f"[raisons] affichage {type(err).__name__} : {err}", flush=True)
            with zone_bot:
                simple.cartes_bot(bk, _pq)
        ui.afficher_cartes_differees(bk, cand)
        bk = ui.depuis_v2(bk)      # nouveau départ à 1000 $ : seulement le modèle corrigé (le fichier garde tout)

        reg = bk[bk["statut"].isin(["Gagné", "Perdu", "Remboursé"])]
        gain = lambda df: df["gain"].astype(float).sum() if len(df) else 0.0
        fiche = lambda df: f"{(df['statut'] == 'Gagné').sum()}-{(df['statut'] == 'Perdu').sum()}"
        il_y_a_7 = (aujourdhui - timedelta(days=7)).isoformat()
        s7 = reg[reg["date"].astype(str) >= il_y_a_7]
        mise7 = s7["mise"].astype(float).sum() if len(s7) else 0.0
        mise_tot = reg["mise"].astype(float).sum() if len(reg) else 0.0
        couleur = lambda x: ui.VERT if x > 0 else ui.ROUGE if x < 0 else None
        ui.stats([(f"Solde {sp}", f"{BANKROLL_DEPART + gain(reg):,.0f} $", couleur(gain(reg))),
                  ("ROI 7 jours", f"{gain(s7) / mise7:+.1%}" if mise7 else "—", couleur(gain(s7))),
                  (f"Profit {sp}", f"{gain(reg) / ui.VALEUR_UNITE:+.1f} u · {mise_tot / ui.VALEUR_UNITE:g} u misés", couleur(gain(reg)))])
        attente = bk[bk["statut"] == "En attente"]
        st.markdown(f"**En attente ({len(attente)})**")
        if len(attente):
            st.dataframe(attente[[c_ for c_ in ["date", "match", "marche", "selection", "cote", "mise", "note"] if c_ in attente]],
                         hide_index=True, width="stretch")
        if len(reg):
            st.markdown("**Historique**")
            st.dataframe(reg.sort_values("date", ascending=False)[["date", "match", "selection", "cote", "statut", "gain"]],
                         hide_index=True, width="stretch")

    with t_res:
        ui.page_resultats(ui.sans_suivis(bk), ico, secret("GITHUB_TOKEN") is not None, BANKROLL_DEPART)
    with z_suivis:
        simple.cartes_suivis(bk, sp, _pq)
    with t_suivis:
        ui.page_suivis(bk, ico)

    if t_bonnes is not None:
        with t_bonnes:
            try:                       # un onglet à part : il ne doit jamais faire planter le reste de la page
                import bonnes
                import parallele
                nbp = module_props(sp)
                bc, sha_bc = gh_lire(bonnes.FICHIERS[sp])
                bc, ch_bc = bonnes.regler(bc, saison, lambda mid: nbp.boxscore(mid, get_json), lambda r, box: regler_prop(r, box, nbp))
                if not parallele.lecture_seule() and _pin and props_lues:
                    neufs = bonnes.candidats(_b365, _pin, a_venir, props_lues["connus"], props_lues["absents"], nbp, datetime.now(TZ), sp)
                    bc, _ch = bonnes.ajouter(bc, neufs)
                    ch_bc = ch_bc or _ch
                if ch_bc and secret("GITHUB_TOKEN") is not None:
                    gh_ecrire(bonnes.FICHIERS[sp], bc, sha_bc)
                bonnes.page(bc, aujourdhui.isoformat(), sp)
                if not parallele.lecture_seule() and not a_venir.empty and secret("GITHUB_TOKEN") is not None:
                    import formes          # 24 déc. : garde 20 matchs par équipe pour la ligne « 📊 Passé x de ses 20 derniers »
                    formes.completer(sp, set(a_venir["dom"]) | set(a_venir["vis"]), saison, nbp, get_json, en_parallele)
            except Exception as err:
                print(f"[bonnes chances] {type(err).__name__} : {err}", flush=True)
                st.warning("L'onglet « Bonnes chances » a rencontré une erreur. Fais une capture et envoie-la à Claude.")

    with t_bless:
        eqs = set(a_venir["dom"]) | set(a_venir["vis"]) if not a_venir.empty else set()
        if bl.empty or not eqs:
            st.info("Aucune blessure à afficher.")
        else:
            b = bl[bl["equipe"].isin(eqs) & bl["statut"].str.lower().isin(STATUTS_ABSENT + ("questionable",))]
            st.dataframe(b.sort_values(["equipe", "pos"])[["equipe", "joueur", "pos", "statut", "blessure", "retour"]],
                         hide_index=True, width="stretch")

    with t_forces:
        f = pd.DataFrame([{"Équipe": e, "Force (points)": round(v, 1)} for e, v in forces.items()]) \
              .sort_values("Force (points)", ascending=False)
        st.dataframe(f, hide_index=True, width="stretch")
        st.caption(f"Avantage domicile : {adv:+.1f} pts · écart-type : {sigma:.1f} pts · "
                   f"{len(saison)} matchs cette saison.")

    if avec_props:
        with onglets[5]:
            props = cand[cand["type"] == "prop"] if not cand.empty else pd.DataFrame()
            if props.empty:
                st.info("Pas encore de cotes de props pour les prochains matchs.")
            else:
                v = props.sort_values("Edge", ascending=False)[["Quand", "Match", "Sélection", "Cote", "Book",
                                                                 "Cote mon site", "Jouable", "p_bot", "Edge", "hist"]]
                v = v.rename(columns={"p_bot": "Bot %", "hist": "Historique",
                                      "Cote mon site": f"Cote {mon_site or 'mon site'}"})
                st.dataframe(v.style.format({"Bot %": "{:.0%}", "Edge": "{:+.1%}"}), hide_index=True, width="stretch")
                if sp == "NBA":
                    st.caption("Bot % = les chances selon Pinnacle quand il a la même ligne, lue en même temps que bet365. Sinon, "
                               "l'ancienne estimation, et le bot ne mise pas. Il faut un avantage d'au moins 3 %. "
                               "Vérifie que le joueur joue avant de miser.")
                else:
                    st.caption(f"Bot % = chance estimée (moyenne des {module_props(sp).NB_MATCHS} derniers matchs du joueur + marché). "
                               "Un pick prop demande un edge d'au moins 6 %. Vérifie que le joueur joue avant de miser.")
