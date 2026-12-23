"""
Page UFC du bot de paris (Streamlit).

Données  : ESPN (calendrier, résultats de tous les combats UFC depuis 2024 : gagnant, méthode, round, temps).
Cotes    : PropLine (mma_ufc) : gagnant (h2h) et, si offert, total de rounds (totals).
Modèle   : cote Elo de chaque combattant calculée sur ses combats UFC, mélangée avec le marché sans marge.
Rounds   : risque de finition par round tiré de l'historique des deux combattants.
"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timedelta
from math import exp, log
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import streamlit as st

import parallele as parallele_

import ui

TZ = ZoneInfo("America/Toronto")
ESPN = "https://site.api.espn.com/apis/site/v2/sports/mma/ufc"
PROPLINE = "https://api.prop-line.com/v1/sports/mma_ufc"
FICHIER_BANKROLL = "bankroll_ufc.csv"
FICHIERS_BANKROLL = ["bankroll_lnh.csv", "bankroll_nfl.csv", "bankroll_nba.csv", "bankroll_ufc.csv"]
COTE_MIN_US, COTE_MAX_US = -250, 300
EDGE_MIN, EDGE_SUSPECT = 0.03, 0.12
NB_PICKS = 50   # 20 déc. : tous les picks qui passent les filtres (plus de top 5)
MISE = 10.0
BANKROLL_DEPART = 1000.0
PREMIERE_ANNEE = 2024
JOURS_A_VENIR = 35          # combats confirmés dans les 5 prochaines semaines
JOURS_COTES = 10            # cotes demandées seulement pour les combats des 10 prochains jours
ELO_K, ELO_DEPART = 40.0, 1500.0
PRIOR_ROUNDS, RISQUE_BASE = 8.0, 0.17   # ~17 % de chances de finir à chaque round en UFC


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum())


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
    p_marche, p_modele = min(0.98, max(0.02, p_marche)), min(0.98, max(0.02, p_modele))
    # Le modèle maison ne peut pas s'éloigner de plus de 20 points du marché (19 déc.) :
    # sinon une seule erreur (mauvaise ligne, stat bizarre) donne un faux avantage de 10 %.
    p_modele = min(p_marche + 0.2, 0.98, max(p_marche - 0.2, 0.02, p_modele))
    return 1 / (1 + exp(-((1 - w) * lg(p_marche) + w * lg(p_modele))))


def en_parallele(fn, elements, travailleurs: int = 8) -> list:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=travailleurs) as ex:
        return list(ex.map(fn, elements))


# ---------------------------------------------------------------- ESPN

def _methode(comp: dict) -> str:
    for d in comp.get("details") or []:
        t = str((d.get("type") or {}).get("text", ""))
        if t.lower().startswith("unofficial winner"):
            t = t[len("unofficial winner"):].strip().lower()
            if "dec" in t:
                return "Décision"
            if "sub" in t:
                return "Soumission"
            if "ko" in t:
                return "KO/TKO"
            return t.capitalize() or "?"
    return "?"


def _minutes(horloge) -> float:
    try:
        m, s = str(horloge).split(":")
        return int(m) + int(s) / 60
    except ValueError:
        return 5.0


def lire_combats(data: dict) -> list[dict]:
    """Un combat par ligne : date, événement, combattants, gagnant, méthode, round, temps."""
    out = []
    for ev in data.get("events", []):
        for comp in ev.get("competitions", []):
            cs = comp.get("competitors") or []
            if len(cs) != 2:
                continue
            stt = comp.get("status") or {}
            fini = bool((stt.get("type") or {}).get("completed"))
            ligne = {"id": comp.get("id"), "date": str(comp.get("date") or ev.get("date") or "")[:16],
                     "evenement": ev.get("name") or ev.get("shortName") or "",
                     "categorie": (comp.get("type") or {}).get("abbreviation", ""),
                     "rounds_prevus": ((comp.get("format") or {}).get("regulation") or {}).get("periods") or 3,
                     "fini": fini, "gagnant_id": None, "methode": None, "round": None, "temps": None}
            for k, c in enumerate(cs[:2]):
                a = c.get("athlete") or {}
                rec = (c.get("records") or [{}])[0].get("summary", "")
                ligne[f"id{k}"] = str(c.get("id") or a.get("id") or "")
                ligne[f"nom{k}"] = a.get("fullName") or a.get("displayName") or ""
                ligne[f"fiche{k}"] = rec
                if c.get("winner"):
                    ligne["gagnant_id"] = ligne[f"id{k}"]
            if fini:
                ligne["round"] = int(stt.get("period") or ligne["rounds_prevus"])
                ligne["temps"] = stt.get("displayClock") or "5:00"
                ligne["methode"] = _methode(comp)
                ligne["duree"] = (ligne["round"] - 1) * 5 + _minutes(ligne["temps"])
            out.append(ligne)
    return out


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def calendrier(annee: int, _get_json) -> list[str]:
    """Dates (heure de l'Est) des galas UFC d'une année."""
    data = _get_json(f"{ESPN}/scoreboard", {"dates": f"{annee}0615"}) or {}
    jours = set()
    for lg in data.get("leagues", []):
        for c in lg.get("calendar", []):
            try:
                d = datetime.fromisoformat(str(c.get("startDate")).replace("Z", "+00:00")).astimezone(TZ).date()
                jours.add(d.isoformat())
            except (ValueError, AttributeError):
                pass
    return sorted(jours)


@st.cache_data(ttl=30 * 24 * 3600, show_spinner=False)
def gala_passe(jour: str, _get_json) -> list[dict]:
    """Un gala terminé ne change plus : gardé 30 jours."""
    return lire_combats(_get_json(f"{ESPN}/scoreboard", {"dates": jour.replace("-", "")}) or {})


@st.cache_data(ttl=60 * 60, show_spinner=False)
def gala_recent(jour: str, _get_json) -> list[dict]:
    return lire_combats(_get_json(f"{ESPN}/scoreboard", {"dates": jour.replace("-", "")}) or {})


@st.cache_data(ttl=6 * 3600, show_spinner="Historique UFC (rapide après la 1re fois)…")
def historique(aujourdhui: str, _get_json) -> pd.DataFrame:
    """Tous les combats UFC depuis PREMIERE_ANNEE jusqu'aux 5 prochaines semaines.
    Les galas terminés sont gardés dans GitHub (cache_ufc.csv) : on ne les redemande jamais."""
    import memoire
    auj = date.fromisoformat(aujourdhui)
    jours = [j for a in range(PREMIERE_ANNEE, auj.year + 2) for j in calendrier(a, _get_json)]
    jours = [j for j in jours if j <= (auj + timedelta(days=JOURS_A_VENIR)).isoformat()]
    limite = (auj - timedelta(days=4)).isoformat()
    cache, sha = memoire.lire("cache_ufc.csv")
    if not cache.empty and {"id", "jour", "gagnant_id"} <= set(cache.columns):
        for c_ in ("id", "id0", "id1", "gagnant_id"):
            cache[c_] = cache[c_].map(memoire.texte_id)
        cache["jour"] = cache["jour"].astype(str)
        cache["fini"] = cache["fini"].astype(bool)
        for c_ in ("nom0", "nom1", "fiche0", "fiche1", "methode", "temps", "evenement", "categorie"):
            if c_ in cache:
                cache[c_] = cache[c_].fillna("").astype(str)
        cache = cache[cache["jour"] < limite]
    else:
        cache = pd.DataFrame(columns=["jour"])
    deja = set(cache["jour"])
    a_lire = [j for j in jours if j >= limite or j not in deja]
    res = en_parallele(lambda j: gala_passe(j, _get_json) if j < limite else gala_recent(j, _get_json), a_lire)
    neuf = pd.DataFrame([dict(c, jour=j) for j, lst in zip(a_lire, res) for c in lst])
    passes_neufs = neuf[neuf["jour"] < limite] if not neuf.empty else neuf
    if not passes_neufs.empty:
        memoire.ecrire("cache_ufc.csv", pd.concat([cache, passes_neufs], ignore_index=True), sha)
    df = pd.concat([cache, neuf], ignore_index=True) if not neuf.empty else cache
    if df.empty or "id" not in df:
        return pd.DataFrame()
    df["gagnant_id"] = df["gagnant_id"].map(memoire.texte_id)
    return df.drop_duplicates("id", keep="last").sort_values("date").reset_index(drop=True)


# ---------------------------------------------------------------- modèle

def cotes_elo(passes: pd.DataFrame) -> dict[str, float]:
    """Cote Elo de chaque combattant après ses combats UFC (ordre chronologique)."""
    elo: dict[str, float] = {}
    for _, f in passes.iterrows():
        if not f["gagnant_id"]:
            continue
        a, b = f["id0"], f["id1"]
        ra, rb = elo.get(a, ELO_DEPART), elo.get(b, ELO_DEPART)
        pa = 1 / (1 + 10 ** ((rb - ra) / 400))
        sa = 1.0 if f["gagnant_id"] == a else 0.0
        k = ELO_K * (1.15 if f["methode"] in ("KO/TKO", "Soumission") else 1.0)
        elo[a], elo[b] = ra + k * (sa - pa), rb - k * (sa - pa)
    return elo


def p_elo(elo: dict, a: str, b: str) -> float:
    return 1 / (1 + 10 ** ((elo.get(b, ELO_DEPART) - elo.get(a, ELO_DEPART)) / 400))


def fiche_combattant(passes: pd.DataFrame, fid: str) -> dict:
    """Stats UFC d'un combattant (depuis PREMIERE_ANNEE)."""
    f = passes[(passes["id0"] == fid) | (passes["id1"] == fid)]
    v = f[f["gagnant_id"] == fid]
    d = f[(f["gagnant_id"].fillna("") != "") & (f["gagnant_id"] != fid)]
    compte = lambda df, m: int((df["methode"] == m).sum())
    serie, sens = 0, None
    for _, x in f.iloc[::-1].iterrows():
        r = "V" if x["gagnant_id"] == fid else ("D" if x["gagnant_id"] else "N")
        if sens is None:
            sens = r
        if r != sens:
            break
        serie += 1
    rounds = float(f["duree"].sum() / 5) if len(f) else 0.0
    finis = int(f["methode"].isin(["KO/TKO", "Soumission"]).sum())
    return {"combats": len(f), "V": len(v), "D": len(d),
            "V_ko": compte(v, "KO/TKO"), "V_sub": compte(v, "Soumission"), "V_dec": compte(v, "Décision"),
            "D_ko": compte(d, "KO/TKO"), "D_sub": compte(d, "Soumission"), "D_dec": compte(d, "Décision"),
            "duree_moy": float(f["duree"].mean()) if len(f) else None,
            "rounds": rounds, "finitions": finis,
            "serie": f"{serie} {'victoire' if sens == 'V' else 'défaite'}{'s' if serie > 1 else ''}" if sens in ("V", "D") else "—",
            "forme": " ".join("✅" if x == fid else "❌" if x else "➖" for x in f["gagnant_id"].tail(5))}


def risque_par_round(fa: dict, fb: dict) -> float:
    """Chance qu'un round se termine par finition, selon l'historique des deux (tiré vers la moyenne UFC)."""
    fin = fa["finitions"] + fb["finitions"]
    rds = fa["rounds"] + fb["rounds"]
    return (fin + PRIOR_ROUNDS * RISQUE_BASE) / (rds + PRIOR_ROUNDS)


def p_plus_rounds(h: float, ligne: float) -> float:
    """Chance que le combat dépasse « ligne » rounds (ex. 1.5 = après 2:30 du 2e round)."""
    return (1 - h) ** ligne


# ---------------------------------------------------------------- cotes

@parallele_.en_arriere_plan(ttl=30 * 60, texte="Cotes UFC…")
def cotes_ufc(cle: str, jusqua: str, _get_json) -> pd.DataFrame:
    evts = _get_json(f"{PROPLINE}/events", {"apiKey": cle}) or []
    import parallele
    _get_json = parallele.avance(_get_json, [
        (f"{PROPLINE}/events/{e['id']}/odds", {"apiKey": cle, "markets": "h2h,totals", "oddsFormat": "american"})
        for e in evts if isinstance(e, dict) and str(e.get("commence_time", ""))[:10] <= jusqua])
    lignes = []
    for ev in evts:
        if not isinstance(ev, dict) or str(ev.get("commence_time", ""))[:10] > jusqua:
            continue
        a, b = ev.get("away_team", ""), ev.get("home_team", "")
        url = f"{PROPLINE}/events/{ev['id']}/odds"
        data = _get_json(url, {"apiKey": cle, "markets": "h2h,totals", "oddsFormat": "american"})
        if not data:   # « totals » pas offert : on redemande seulement le gagnant
            data = _get_json(url, {"apiKey": cle, "markets": "h2h", "oddsFormat": "american"}) or {}
        for bk in data.get("bookmakers", []):
            for mk in bk.get("markets", []):
                if mk.get("key") not in ("h2h", "totals"):
                    continue
                for o in mk.get("outcomes", []):
                    if o.get("price") is None:
                        continue
                    nom = str(o.get("name", ""))
                    if mk["key"] == "totals":
                        if o.get("point") is None or nom.lower() not in ("over", "under"):
                            continue
                        nom = "Plus" if nom.lower() == "over" else "Moins"
                    lignes.append({"combat": f"{a} vs {b}", "a": a, "b": b, "debut": ev.get("commence_time", ""),
                                   "book": bk.get("key"), "marche": mk["key"], "sel": nom,
                                   "point": float(o["point"]) if o.get("point") is not None else None,
                                   "cote": int(o["price"])})
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------- règlement

def regler(r, combat: dict):
    if not combat["gagnant_id"] and combat.get("methode") != "Décision":
        return "Remboursé", 0.0      # sans décision / annulé
    if r["marche"] == "Gagnant":
        g = combat["nom0"] if combat["gagnant_id"] == combat["id0"] else combat["nom1"]
        if not combat["gagnant_id"]:
            return "Remboursé", 0.0  # match nul
        res = 1 if norm(g) == norm(str(r["selection"])) else -1
    else:   # Rounds
        diff = combat["duree"] - float(r["point"]) * 5
        res = 0 if abs(diff) < 1e-9 else (1 if (diff > 0) == str(r["selection"]).startswith("Plus") else -1)
    if res == 1:
        return "Gagné", round(float(r["mise"]) * (cote_en_decimal(float(r["cote"])) - 1), 2)
    if res == 0:
        return "Remboursé", 0.0
    return "Perdu", -float(r["mise"])


# ---------------------------------------------------------------- page

def page(cle: str, get_json, gh_lire, gh_ecrire, secret):
    import memoire
    memoire.brancher(gh_lire, gh_ecrire)
    aujourdhui = datetime.now(TZ).date()
    reglages = st.expander("⚙️ Réglages")
    with reglages:
        poids = st.slider("Poids de ton modèle (UFC)", 0.0, 0.6, 0.15, 0.05, key="poids_UFC",
                          help="0 = 100 % marché. En UFC, le marché est dur à battre : reste bas.")
        st.caption("Les cotes se mettent à jour toutes seules aux 30 minutes.")
        if st.button("Mettre les cotes à jour maintenant", key="maj_ufc"):
            cotes_ufc.clear()
            gala_recent.clear()
            historique.clear()
            st.rerun()

    ui.etape("UFC historique")
    hist = historique(aujourdhui.isoformat(), get_json)
    if hist.empty:
        st.error("Impossible de charger les combats UFC depuis ESPN. Réessaie plus tard.")
        return
    passes = hist[hist["fini"]]
    a_venir = hist[(~hist["fini"]) & (hist["jour"] >= aujourdhui.isoformat())]
    elo = cotes_elo(passes)
    fiches = {}

    def fiche(fid):
        if fid not in fiches:
            fiches[fid] = fiche_combattant(passes, fid)
        return fiches[fid]

    ui.etape("UFC cotes")
    c = cotes_ufc(cle, (aujourdhui + timedelta(days=JOURS_COTES)).isoformat(), get_json)
    c = ui.nettoyer_cotes(c, ["combat", "marche", "sel", "point"])
    with reglages:
        mon_site = st.session_state["choisir_mon_site"](list(c["book"]) if not c.empty else [], "site_ufc")
    jouable = st.session_state["jouable"]

    # ---- chaque combat à venir : chances du bot + candidats
    candidats, lignes_combats = [], []
    for _, f in a_venir.iterrows():
        n0, n1 = f["nom0"], f["nom1"]
        p0_mod = p_elo(elo, f["id0"], f["id1"])
        h = risque_par_round(fiche(f["id0"]), fiche(f["id1"]))
        cf = pd.DataFrame()
        if not c.empty:
            cf = c[c["combat"].apply(lambda x: {norm(y) for y in x.split(" vs ")} == {norm(n0), norm(n1)})]
        try:
            debut = datetime.fromisoformat(str(f["date"]).replace("Z", "+00:00") + ("" if "+" in str(f["date"]) else "+00:00")).astimezone(TZ)
            quand = debut.strftime("%a %d %b")
        except ValueError:
            quand = f["jour"]
        p0_m = None
        gh2h = cf[cf["marche"] == "h2h"] if not cf.empty else cf
        if not gh2h.empty:
            par_site = []
            for _, gb in gh2h.groupby("book"):
                d0 = gb[gb["sel"].map(norm) == norm(n0)]
                d1 = gb[gb["sel"].map(norm) == norm(n1)]
                if not d0.empty and not d1.empty:
                    i0, i1 = cote_en_proba(d0["cote"].iloc[0]), cote_en_proba(d1["cote"].iloc[0])
                    par_site.append(i0 / (i0 + i1))
            if par_site:
                pin = gh2h[gh2h["book"].str.contains("pinnacle", case=False, na=False)]
                p0_m = float(np.mean(par_site))
                if pin["sel"].nunique() == 2:
                    d0 = pin[pin["sel"].map(norm) == norm(n0)]
                    d1 = pin[pin["sel"].map(norm) == norm(n1)]
                    if not d0.empty and not d1.empty:
                        i0, i1 = cote_en_proba(d0["cote"].iloc[0]), cote_en_proba(d1["cote"].iloc[0])
                        p0_m = i0 / (i0 + i1)
        p0 = melanger(p0_m, p0_mod, poids) if p0_m is not None else p0_mod
        lignes_combats.append({"Quand": quand, "Combat": f"{n0} vs {n1}", "Catégorie": f["categorie"],
                               "Chances": f"{n0.split()[-1]} {p0:.0%} · {n1.split()[-1]} {1 - p0:.0%}",
                               "Source": "bot + marché" if p0_m is not None else "bot seulement",
                               "Va à la décision": f"{p_plus_rounds(h, f['rounds_prevus']) :.0%}",
                               "id0": f["id0"], "id1": f["id1"], "nom0": n0, "nom1": n1, "p0": p0,
                               "evenement": f["evenement"], "rounds_prevus": f["rounds_prevus"]})
        if cf.empty:
            continue
        base = {"Quand": quand, "debut_tri": str(f["date"]), "jour": f["jour"], "Match": f"{n0} vs {n1}",
                "combat_id": f["id"]}
        # gagnant
        if p0_m is not None:
            for nom, p_b, p_m in ((n0, p0, p0_m), (n1, 1 - p0, 1 - p0_m)):
                gs = gh2h[gh2h["sel"].map(norm) == norm(nom)]
                if gs.empty:
                    continue
                best = gs.loc[gs["cote"].apply(cote_en_decimal).idxmax()]
                site = gs[gs["book"] == mon_site] if mon_site else gs.iloc[0:0]
                fi = fiche(f["id0"] if nom == n0 else f["id1"])
                candidats.append(dict(base, **{"Marché": "Gagnant", "Sélection": nom, "point": None,
                                               "Cote": int(best["cote"]), "Book": best["book"],
                                               "Cote mon site": int(site["cote"].iloc[0]) if not site.empty else None,
                                               "p_marche": p_m, "p_bot": p_b,
                                               "info": f"Gagnant du combat · UFC {fi['V']}-{fi['D']} · forme {fi['forme'] or '—'}"}))
        # total de rounds
        gt = cf[cf["marche"] == "totals"]
        principale = ui.ligne_principale(gt).get("totals") if not gt.empty else None
        for pt, gp in gt.groupby("point"):
            if pt >= f["rounds_prevus"] or pt != principale:
                continue                  # seulement la ligne principale (pas les lignes alternatives)
            par_site = []
            for _, gb in gp.groupby("book"):
                if gb["sel"].nunique() == 2:
                    ip = cote_en_proba(gb[gb["sel"] == "Plus"]["cote"].iloc[0])
                    im = cote_en_proba(gb[gb["sel"] == "Moins"]["cote"].iloc[0])
                    par_site.append(ip / (ip + im))
            if not par_site:
                continue
            pp_m, pp_mod = float(np.mean(par_site)), p_plus_rounds(h, pt)
            for sel, p_m, p_mod in (("Plus", pp_m, pp_mod), ("Moins", 1 - pp_m, 1 - pp_mod)):
                gs = gp[gp["sel"] == sel]
                if gs.empty:
                    continue
                best = gs.loc[gs["cote"].apply(cote_en_decimal).idxmax()]
                site = gs[gs["book"] == mon_site] if mon_site else gs.iloc[0:0]
                candidats.append(dict(base, **{"Marché": "Rounds", "Sélection": f"{sel} de {pt:g} rounds",
                                               "point": pt, "Cote": int(best["cote"]), "Book": best["book"],
                                               "Cote mon site": int(site["cote"].iloc[0]) if not site.empty else None,
                                               "p_marche": p_m, "p_bot": melanger(p_m, p_mod, poids),
                                               "info": f"Durée du combat · {h:.0%} de risque de finition par round"}))

    cand = pd.DataFrame(candidats)
    if not cand.empty:   # picks seulement pour les combats d'aujourd'hui (demande du 18 déc.)
        cand = cand[cand["jour"].astype(str) == aujourdhui.isoformat()]
        cand = ui.sur_mon_site(cand, mon_site)
    top = pd.DataFrame()
    if not cand.empty:
        cand["Edge"] = cand["p_bot"] * cand["Cote"].apply(cote_en_decimal) - 1
        cand["edge_min"] = ui.seuils_edge(cand, EDGE_MIN)
        cand["Cote min."] = [proba_vers_us(min(0.999, p / (1 + ui.seuil_affiche(e)))) for p, e in zip(cand["p_bot"], cand["edge_min"])]
        cand["Jouable"] = [jouable(x, m) for x, m in zip(cand["Cote mon site"], cand["Cote min."])]
        cand["Note"] = ["edge trop beau, revérifier la cote" if e > EDGE_SUSPECT else "" for e in cand["Edge"]]
        cand["Sous-titre"] = cand["info"]
        ok = cand[(cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["Edge"] >= cand["edge_min"])
                  & (cand["Edge"] <= EDGE_SUSPECT)]   # « trop beau » = probablement une erreur
        top = ok.sort_values("Edge", ascending=False).drop_duplicates("Match").head(NB_PICKS)
        top = ui.appliquer_pause(top, "UFC")

    t_top, t_res, t_suivis, t_combats, t_fighters, t_bank = st.tabs(
        ["Top picks", "Résultats", "👀 Suivis", "Combats", "Combattants", "Bankroll"])

    with t_top:
        ui.bandeau("Le bot mélange la forme des combattants (Elo UFC) avec les cotes des sites. "
                   "Vert ✅ = joue-le · Rouge ❌ = passe ton tour.")
        if cand.empty:
            ui.vide("Pas de gala UFC aujourd'hui",
                    "Les picks apparaissent le jour du gala. Regarde l'onglet Combats en attendant.")
        elif top.empty:
            ui.cartes_differees(top, mon_site, "Quand", "🥊")   # tes picks encore en jeu, s'il y en a
            ui.vide("Aucune cote payante", "Aucun pari ne passe les règles. Les plus proches :")
            st.write("")
            ui.cartes(cand[cand["Edge"] <= EDGE_SUSPECT].sort_values("Edge", ascending=False).head(3),
                      mon_site, "Quand", "🥊", attenue=True)
        else:
            ui.cartes_differees(top, mon_site, "Quand", "🥊")
        ui.heure_analyse(TZ)

    with t_combats:
        if not lignes_combats:
            st.info(f"Aucun combat UFC confirmé dans les {JOURS_A_VENIR} prochains jours.")
        else:
            lc = pd.DataFrame(lignes_combats)
            for ev_nom, g in lc.groupby("evenement", sort=False):
                st.markdown(f"**{ev_nom}** · {g['Quand'].iloc[0]}")
                st.dataframe(g[["Combat", "Catégorie", "Chances", "Va à la décision", "Source"]],
                             hide_index=True, width="stretch")
            st.caption("Chances = chance de gagner selon le bot (cote Elo sur les combats UFC depuis "
                       f"{PREMIERE_ANNEE}), mélangée avec le marché quand les cotes sont sorties.")

    with t_fighters:
        if not lignes_combats:
            st.info("Aucun combattant avec un combat confirmé.")
        else:
            lc = pd.DataFrame(lignes_combats)
            choix = {f"{r['nom0']} vs {r['nom1']}": r for _, r in lc.iterrows()}
            cle_c = st.selectbox("Combat", list(choix), key="ufc_combat")
            r = choix[cle_c]
            cols = st.columns(2)
            for col, k, p in ((cols[0], 0, r["p0"]), (cols[1], 1, 1 - r["p0"])):
                fid, nom = r[f"id{k}"], r[f"nom{k}"]
                fi = fiche(fid)
                rec = hist[hist["id0"] == fid]["fiche0"].tolist() + hist[hist["id1"] == fid]["fiche1"].tolist()
                with col:
                    st.markdown(f"**{nom}**")
                    st.metric("Chance de gagner", f"{p:.0%}")
                    st.caption(f"Fiche pro : {rec[-1] if rec else '—'} · Elo {elo.get(fid, ELO_DEPART):.0f}")
                    st.markdown(
                        f"UFC depuis {PREMIERE_ANNEE} : **{fi['V']}-{fi['D']}**  \n"
                        f"Victoires : {fi['V_ko']} KO · {fi['V_sub']} soum. · {fi['V_dec']} déc.  \n"
                        f"Défaites : {fi['D_ko']} KO · {fi['D_sub']} soum. · {fi['D_dec']} déc.  \n"
                        f"Série : {fi['serie']}  \n"
                        f"Durée moyenne : {fi['duree_moy']:.1f} min" if fi["duree_moy"] is not None else
                        "Premier combat UFC dans nos données.")
                    st.markdown(f"Forme : {fi['forme'] or '—'}")
            st.markdown("**Derniers combats**")
            for k in (0, 1):
                fid, nom = r[f"id{k}"], r[f"nom{k}"]
                f = passes[(passes["id0"] == fid) | (passes["id1"] == fid)].tail(8).iloc[::-1]
                if f.empty:
                    continue
                st.caption(nom)
                st.dataframe(pd.DataFrame([{
                    "Date": x["jour"],
                    "Adversaire": x["nom1"] if x["id0"] == fid else x["nom0"],
                    "Rés.": "✅ V" if x["gagnant_id"] == fid else ("❌ D" if x["gagnant_id"] else "➖"),
                    "Méthode": x["methode"], "Round": int(x["round"]) if pd.notna(x["round"]) else "", "Temps": x["temps"]}
                    for _, x in f.iterrows()]), hide_index=True, width="stretch")

    ui.etape("UFC bankroll")
    with t_bank:
        bk, sha = gh_lire(FICHIER_BANKROLL)
        if bk.empty:
            bk = pd.DataFrame(columns=["date", "jour", "match", "marche", "selection", "point", "cote", "mise",
                                       "statut", "gain", "combat_id"])
        if "combat_id" not in bk:
            bk["combat_id"] = None
        bk = bk.astype({"gain": float, "mise": float, "statut": str, "selection": str, "match": str})
        bk["date"] = bk["date"].astype(str)
        change = False
        if True:
            maintenant = datetime.now(TZ).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M")
            pas_commences = {str(f["id"]) for _, f in a_venir.iterrows() if str(f["date"]) > maintenant}
            def _lignes(df_):
                return [{"date": aujourdhui.isoformat(), "jour": r["jour"], "match": r["Match"], "marche": r["Marché"],
                         "selection": r["Sélection"], "point": r["point"], "cote": r["Cote"], "mise": ui.unites(float(r["p_bot"]), float(r["Cote"])) * ui.VALEUR_UNITE,
                         "statut": "En attente", "gain": 0.0, "combat_id": r["combat_id"], **ui.champs_suivi(r)}
                        for _, r in df_.iterrows()] if df_ is not None and not df_.empty else []
            nouveaux = _lignes(top)
            _modif = lambda r: str(r.get("combat_id")) in pas_commences
            if not c.empty:     # sans cotes (PropLine en panne), on ne retire rien
                bk, _c = ui.remplacer_picks(bk, nouveaux, _modif, fichier=FICHIER_BANKROLL,
                                            maintien=ui.a_maintenir(cand, EDGE_MIN))
                change = change or _c
            ui.noter_analyse("UFC", cand, top, gh_lire, gh_ecrire)    # 22 déc. : lignes regardées à ce passage
            _aur = ui.auraient_ete_mises(cand, top, COTE_MIN_US, COTE_MAX_US, EDGE_SUSPECT)
            bk, _ch = ui.ajouter_suivis(bk, _lignes(ui.paris_proches(cand, pd.concat([top, _aur]), EDGE_SUSPECT)),
                                        _modif, auraient=_lignes(_aur))
            change = change or _ch
            bk, _ch = ui.noter_fermeture(bk, cand, _modif)      # 22 déc. : chances du marché avant le match (CLV)
            change = change or _ch
        par_id = {str(x["id"]): x for _, x in passes.iterrows()}
        for i, r in bk[bk["statut"].isin(["En attente", "Suivi"])].iterrows():
            combat = par_id.get(str(r.get("combat_id")))
            if combat is None:   # anciens paris sans id : on cherche par noms
                noms = {norm(x) for x in str(r["match"]).split(" vs ")}
                m = passes[[{norm(a), norm(b)} == noms for a, b in zip(passes["nom0"], passes["nom1"])]]
                m = m[m["jour"] >= str(r.get("jour") or r["date"])[:10]]
                combat = m.iloc[0] if not m.empty else None
            if combat is not None:
                st_, gn_ = regler(r, combat)
                bk.at[i, "statut"], bk.at[i, "gain"] = ui.statut_regle(r["statut"], st_), gn_
                change = True
        if secret("GITHUB_TOKEN") is None:
            st.warning("Bankroll non sauvegardée : ajoute GITHUB_TOKEN et GITHUB_REPO dans les Secrets.")
        elif change:
            gh_ecrire(FICHIER_BANKROLL, bk, sha)
        ui.afficher_cartes_differees(bk, cand)
        bk = ui.depuis_v2(bk)      # nouveau départ à 1000 $ : seulement le modèle corrigé (le fichier garde tout)
        reg = bk[bk["statut"].isin(["Gagné", "Perdu", "Remboursé"])]
        gain = reg["gain"].astype(float).sum() if len(reg) else 0.0
        mise_tot = reg["mise"].astype(float).sum() if len(reg) else 0.0
        coul = lambda x: ui.VERT if x > 0 else ui.ROUGE if x < 0 else None
        ui.stats([("Solde UFC", f"{BANKROLL_DEPART + gain:,.0f} $", coul(gain)),
                  ("Paris réglés", str(len(reg)), None),
                  ("Profit UFC", f"{gain / ui.VALEUR_UNITE:+.1f} u · {mise_tot / ui.VALEUR_UNITE:g} u misés", coul(gain))])
        attente = bk[bk["statut"] == "En attente"]
        st.markdown(f"**En attente ({len(attente)})**")
        if len(attente):
            st.dataframe(attente[[c_ for c_ in ["date", "match", "selection", "cote", "mise", "note"] if c_ in attente]],
                         hide_index=True, width="stretch")

    with t_res:
        ui.page_resultats(ui.sans_suivis(bk), "🥊", secret("GITHUB_TOKEN") is not None, BANKROLL_DEPART)
    with t_suivis:
        ui.page_suivis(bk, "🥊")
