"""
Page NFL du bot de paris (Streamlit).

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

import ui

TZ = ZoneInfo("America/Toronto")
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
PROPLINE = "https://api.prop-line.com/v1/sports/football_nfl"

LAM = 4.0                 # lissage des forces (en « matchs fictifs » de 0 point d'écart)
QB_PENALITE = 4.0         # points perdus quand le quart titulaire est absent (estimation)
PRIOR_MATCHS = 4          # pour les totaux : une équipe avec peu de matchs reste proche de la moyenne
COTE_MIN_US, COTE_MAX_US = -200, 250
EDGE_MIN, EDGE_SUSPECT = 0.03, 0.12
NB_PICKS = 5
MISE = 10.0
BANKROLL_DEPART = 1000.0
FICHIER_BANKROLL = "bankroll_nfl.csv"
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


def melanger(p_marche: float, p_modele: float, w: float) -> float:
    lg = lambda p: log(p / (1 - p))
    p_modele = min(0.98, max(0.02, p_modele))
    return 1 / (1 + exp(-((1 - w) * lg(p_marche) + w * lg(p_modele))))


def debut_saison(j: date) -> date:
    return date(j.year if j.month >= 6 else j.year - 1, 9, 1)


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

def en_parallele(fn, elements, travailleurs: int = 8) -> list:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=travailleurs) as ex:
        return list(ex.map(fn, elements))


def evenements_par_jour(d0: date, d1: date, _get_json) -> list[dict]:
    """ESPN refuse les plages de dates : on demande chaque journée, plusieurs à la fois."""
    jours = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    res = en_parallele(lambda j: (_get_json(f"{ESPN}/scoreboard", {"dates": f"{j:%Y%m%d}"}) or {}).get("events", []),
                       jours)
    return [e for lst in res for e in lst]


@st.cache_data(ttl=6 * 3600, show_spinner="Chargement de la saison NFL (1 à 2 min la première fois)…")
def charger_saison(jusqua: str, _get_json) -> pd.DataFrame:
    fin = date.fromisoformat(jusqua)
    evs = evenements_par_jour(debut_saison(fin), fin, _get_json)
    df = pd.DataFrame([m for m in (lire_match(e) for e in evs) if m])
    if df.empty:
        return df
    df = df.drop_duplicates("id")
    return df[(df["etat"] == "post") & (df["type"].isin([2, 3]))].sort_values("debut").reset_index(drop=True)


@st.cache_data(ttl=30 * 60, show_spinner="Matchs à venir…")
def matchs_a_venir(jour: str, _get_json) -> pd.DataFrame:
    d = date.fromisoformat(jour)
    evs = evenements_par_jour(d, d + timedelta(days=7), _get_json)
    df = pd.DataFrame([m for m in (lire_match(e) for e in evs) if m])
    if df.empty:
        return df
    df = df.drop_duplicates("id")
    return df[df["etat"] == "pre"].sort_values("debut").reset_index(drop=True)


@st.cache_data(ttl=12 * 3600, show_spinner="Quarts-arrières partants…")
def quarts_recents(ids_matchs: tuple[str, ...], _get_json) -> pd.DataFrame:
    """Quart avec le plus de passes, pour chaque équipe et chaque match donné."""
    def tentatives(a):
        try:
            return int(str(a["stats"][0]).split("/")[1])
        except Exception:
            return 0

    def lire(mid):
        s = _get_json(f"{ESPN}/summary", {"event": mid}) or {}
        out = []
        for eq in s.get("boxscore", {}).get("players", []):
            for st_ in eq.get("statistics", []):
                if st_.get("name") == "passing" and st_.get("athletes"):
                    qb = max(st_["athletes"], key=tentatives)
                    out.append({"match_id": mid, "equipe": eq["team"]["abbreviation"],
                                "qb": qb["athlete"]["displayName"]})
        return out

    return pd.DataFrame([x for lst in en_parallele(lire, list(ids_matchs)) for x in lst])


@st.cache_data(ttl=60 * 60, show_spinner=False)
def blessures(_get_json) -> pd.DataFrame:
    data = _get_json(f"{ESPN}/injuries") or {}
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


@st.cache_data(ttl=15 * 60, show_spinner=False)
def evenements_propline(cle: str, _get_json) -> list[dict]:
    evts = _get_json(f"{PROPLINE}/events", {"apiKey": cle}) or []
    return [{"visiteur": e.get("away_team"), "domicile": e.get("home_team"), "début": e.get("commence_time")}
            for e in evts if isinstance(e, dict)]


@st.cache_data(ttl=15 * 60, show_spinner="Cotes NFL…")
def cotes(cle: str, matchs: tuple[tuple[str, str, str, str], ...], _get_json) -> pd.DataFrame:
    evts = _get_json(f"{PROPLINE}/events", {"apiKey": cle}) or []
    lignes = []
    for vis, dom, nom_vis, nom_dom in matchs:
        ev = next((e for e in evts if norm(e.get("home_team", "")) == norm(nom_dom)
                   and norm(e.get("away_team", "")) == norm(nom_vis)), None)
        if not ev:
            continue
        data = _get_json(f"{PROPLINE}/events/{ev['id']}/odds",
                         {"apiKey": cle, "markets": "h2h,spreads,totals", "oddsFormat": "american"}) or {}
        for bk in data.get("bookmakers", []):
            for mk in bk.get("markets", []):
                for o in mk.get("outcomes", []):
                    if o.get("price") is None:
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

def construire_modele(saison: pd.DataFrame):
    equipes = sorted(set(saison["dom"]) | set(saison["vis"]))
    idx = {e: i for i, e in enumerate(equipes)}
    X = np.zeros((len(saison), len(equipes) + 1))
    for k, (d, v, neutre) in enumerate(zip(saison["dom"], saison["vis"], saison["neutre"])):
        X[k, idx[d]], X[k, idx[v]], X[k, -1] = 1, -1, 0 if neutre else 1
    y = (saison["pd"] - saison["pv"]).values.astype(float)
    P = np.eye(X.shape[1]) * LAM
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
    sd_total = max(9.0, float(tot.std()) * 0.9)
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


# ---------------------------------------------------------------- page

def page(cle: str, get_json, gh_lire, gh_ecrire, secret):
    aujourdhui = datetime.now(TZ).date()
    with st.expander("⚙️ Réglages"):
        poids = st.slider("Poids de ton modèle (NFL)", 0.0, 1.0, 0.3, 0.1, key="poids_nfl",
                          help="0 = 100 % marché, 1 = 100 % ton modèle.")

    saison = charger_saison(aujourdhui.isoformat(), get_json)
    if saison.empty:
        st.error("Impossible de charger la saison NFL depuis ESPN. Réessaie plus tard.")
        return
    forces, adv, sigma, stats, moy_eq, sd_total = construire_modele(saison)
    a_venir = matchs_a_venir(aujourdhui.isoformat(), get_json)

    # Quart habituel = celui qui a lancé le plus de passes lors des 3 derniers matchs de l'équipe
    derniers = set()
    for e in set(a_venir["dom"]) | set(a_venir["vis"]) if not a_venir.empty else set():
        derniers |= set(saison[(saison["dom"] == e) | (saison["vis"] == e)].tail(3)["id"])
    qbs = quarts_recents(tuple(sorted(derniers)), get_json)
    bl = blessures(get_json)
    nom_vers_abbr = {}
    for _, m in pd.concat([saison, a_venir]).iterrows():
        nom_vers_abbr[norm(m["nom_dom"])] = m["dom"]
        nom_vers_abbr[norm(m["nom_vis"])] = m["vis"]
    if not bl.empty:
        bl["equipe"] = bl["equipe_nom"].map(lambda n: nom_vers_abbr.get(norm(n)))

    def info_qb(eq):
        """(quart habituel, statut, pénalité en points)"""
        q = qbs[qbs["equipe"] == eq] if not qbs.empty else qbs
        if q.empty:
            return None, "", 0.0
        habituel = q["qb"].mode().iloc[0]
        statut = ""
        if not bl.empty:
            b = bl[(bl["equipe"] == eq) & (bl["joueur"].map(norm) == norm(habituel))]
            if not b.empty:
                statut = b["statut"].iloc[0]
        pen = QB_PENALITE if statut.lower() in STATUTS_ABSENT else 0.0
        return habituel, statut, pen

    # ---- candidats
    cts = cotes(cle, tuple((m["vis"], m["dom"], m["nom_vis"], m["nom_dom"]) for _, m in a_venir.iterrows()),
                get_json) if not a_venir.empty else pd.DataFrame()
    mon_site = st.session_state["choisir_mon_site"](list(cts["book"]) if not cts.empty else [], "site_nfl")
    jouable = st.session_state["jouable"]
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
        note_qb = " · ".join(f"QB {q} : {s}" for q, s in ((qd, sd_), (qv, sv_)) if s)
        lignes_matchs.append({"Quand": quand, "Match": match, f"QB {vis}": qv or "?", f"QB {dom}": qd or "?",
                              "Écart prévu (dom.)": round(marge, 1), "Total prévu": round(total_att, 1),
                              "Note": note_qb})
        c = cts[cts["match"] == match] if not cts.empty else pd.DataFrame()
        if c.empty:
            continue
        for (marche, pa), gp in c.assign(pa=c["point"].abs().fillna(0)).groupby(["marche", "pa"]):
            sels = sorted(gp["sel"].unique())
            if len(sels) != 2:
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
                candidats.append({"Quand": quand, "Match": match, "Marché": etq, "Sélection": txt, "point": pt,
                                  "Cote": int(best["cote"]), "Book": best["book"], "p_marche": p_m,
                                  "p_bot": melanger(p_m, p_mod, poids), "date_espn": m["date_espn"],
                                  "Cote mon site": int(chez_moi["cote"].iloc[0]) if not chez_moi.empty else None,
                                  "note_qb": note_qb})

    cand = pd.DataFrame(candidats)
    top = pd.DataFrame()
    if not cand.empty:
        cand["Edge"] = cand["p_bot"] * cand["Cote"].apply(cote_en_decimal) - 1
        cand["Cote min."] = [proba_vers_us(min(0.999, p / (1 + EDGE_MIN))) for p in cand["p_bot"]]
        cand["Note"] = [(("⚠️ edge trop beau, revérifier la cote" if e > EDGE_SUSPECT else "") +
                         (" · " + n if n else "")).strip(" ·") for e, n in zip(cand["Edge"], cand["note_qb"])]
        cand["Jouable"] = [jouable(c, mn) for c, mn in zip(cand["Cote mon site"], cand["Cote min."])]
        ok = cand[(cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["Edge"] >= EDGE_MIN)]
        top = ok.sort_values("Edge", ascending=False).drop_duplicates("Match").head(NB_PICKS)

    t_top, t_matchs, t_bank, t_bless, t_forces = st.tabs(["Top picks", "Matchs", "Bankroll", "Blessés", "Forces"])
    cols = ["Quand", "Match", "Marché", "Sélection", "Cote", "Book", "Cote mon site", "Jouable",
            "p_marche", "p_bot", "Edge", "Cote min.", "Note"]
    fmt = {"Marché %": "{:.1%}", "Bot %": "{:.1%}", "Edge": "{:+.1%}"}
    ren = {"p_marche": "Marché %", "p_bot": "Bot %", "Cote mon site": f"Cote {mon_site or 'mon site'}"}

    with t_top:
        ui.bandeau(f"7 prochains jours · cotes de {COTE_MIN_US} à +{COTE_MAX_US} · edge min. {EDGE_MIN:.0%} "
                   "· 1 pari par match")
        if cand.empty:
            ui.vide("Pas encore de cotes", "PropLine n'a pas de cotes pour les prochains matchs.")
            with st.expander("Diagnostic des cotes"):
                evts = evenements_propline(cle, get_json)
                st.write(f"Matchs NFL à venir (ESPN) : {len(a_venir)}")
                st.write(f"Événements NFL chez PropLine : {len(evts)}")
                if evts:
                    st.write(pd.DataFrame(evts[:15]))
        elif top.empty:
            ui.vide("Le marché est juste", "Aucun pari ne passe les règles. Les plus proches :")
            st.write("")
            ui.cartes(cand.sort_values("Edge", ascending=False).head(3), mon_site, "Quand", "🏈", attenue=True)
        else:
            ui.cartes(top, mon_site, "Quand", "🏈")
            st.caption("Vérifie que le quart-arrière titulaire joue avant de miser.")

    with t_matchs:
        if lignes_matchs:
            st.dataframe(pd.DataFrame(lignes_matchs), hide_index=True, width="stretch")
            st.caption("Écart prévu : positif = l'équipe à domicile est favorite. "
                       f"Quart titulaire absent : -{QB_PENALITE:g} points (estimation).")
        else:
            st.info("Aucun match NFL dans les 7 prochains jours.")

    with t_bank:
        bk, sha = gh_lire(FICHIER_BANKROLL)
        if bk.empty:
            bk = pd.DataFrame(columns=["date", "date_espn", "match", "marche", "selection", "point",
                                       "cote", "mise", "statut", "gain"])
        bk = bk.astype({"gain": float, "mise": float, "statut": str, "selection": str, "match": str})
        bk["date"] = bk["date"].astype(str)
        change = False
        if not top.empty:
            deja = set(zip(bk["match"], bk["selection"].astype(str), bk["date_espn"].astype(str)))
            nouveaux = [{"date": aujourdhui.isoformat(), "date_espn": r["date_espn"], "match": r["Match"],
                         "marche": r["Marché"], "selection": r["Sélection"], "point": r["point"],
                         "cote": r["Cote"], "mise": MISE, "statut": "En attente", "gain": 0.0}
                        for _, r in top.iterrows() if (r["Match"], r["Sélection"], str(r["date_espn"])) not in deja]
            if nouveaux:
                bk = pd.concat([bk, pd.DataFrame(nouveaux)], ignore_index=True)
                change = True
        termines = {f"{m['vis']} @ {m['dom']}|{m['date_espn']}": m for _, m in saison.iterrows()}
        for i, r in bk[bk["statut"] == "En attente"].iterrows():
            m = termines.get(f"{r['match']}|{r['date_espn']}")
            if m is not None:
                bk.at[i, "statut"], bk.at[i, "gain"] = regler(r, m)
                change = True
        if secret("GITHUB_TOKEN") is None:
            st.warning("Bankroll non sauvegardée : ajoute GITHUB_TOKEN et GITHUB_REPO dans les Secrets.")
        elif change:
            gh_ecrire(FICHIER_BANKROLL, bk, sha)

        reg = bk[bk["statut"].isin(["Gagné", "Perdu", "Remboursé"])]
        gain = lambda df: df["gain"].astype(float).sum() if len(df) else 0.0
        fiche = lambda df: f"{(df['statut'] == 'Gagné').sum()}-{(df['statut'] == 'Perdu').sum()}"
        il_y_a_7 = (aujourdhui - timedelta(days=7)).isoformat()
        s7 = reg[reg["date"].astype(str) >= il_y_a_7]
        mise7 = s7["mise"].astype(float).sum() if len(s7) else 0.0
        autre, _ = gh_lire("bankroll_lnh.csv")
        gain_lnh = autre.loc[autre["statut"].isin(["Gagné", "Perdu", "Remboursé", "Annulé"]), "gain"].astype(float).sum() \
            if not autre.empty else 0.0
        couleur = lambda x: ui.VERT if x > 0 else ui.ROUGE if x < 0 else None
        ui.stats([("Solde NFL", f"{BANKROLL_DEPART + gain(reg):,.0f} $", couleur(gain(reg))),
                  ("ROI 7 jours", f"{gain(s7) / mise7:+.1%}" if mise7 else "—", couleur(gain(s7))),
                  ("LNH + NFL", f"{gain(reg) + gain_lnh:+.0f} $", couleur(gain(reg) + gain_lnh))])
        attente = bk[bk["statut"] == "En attente"]
        st.markdown(f"**En attente ({len(attente)})**")
        if len(attente):
            st.dataframe(attente[["date", "match", "marche", "selection", "cote", "mise"]], hide_index=True, width="stretch")
        if len(reg):
            st.markdown("**Historique**")
            st.dataframe(reg.sort_values("date", ascending=False)[["date", "match", "selection", "cote", "statut", "gain"]],
                         hide_index=True, width="stretch")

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
