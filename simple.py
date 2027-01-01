"""App simplifiée et « 🏆 Top 3 du jour » (1er janv. 2027, demande de Jérémy). AFFICHAGE, plus un seul fichier à part : top3.csv.
Rien ici ne mise, ne change une méthode, ne touche à une bankroll et ne dépense une requête de cotes.

Règle du Top 3, fixée le 31 déc. avant les résultats, à ne pas changer en cours de test :
  - basket « ancienne méthode » et hockey « Suivis, les autres » ; cote de 1,75 et plus ; 50 % de chances et plus ; un seul par match ;
  - les 3 plus probables au passage de 14 h (page NBA, qui passe après la page LNH) ; les passages suivants complètent s'il en manque ;
  - un pick noté n'est jamais retiré ni remplacé, même si le joueur ne joue pas (il est alors remboursé)."""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

FICHIER = "top3.csv"
DEBUT = "2027-01-01"
NB, COTE_MIN, CHANCES_MIN, HEURE = 3, 1.75, 0.50, 14
MARGE = timedelta(minutes=5)            # un match qui commence dans moins de 5 minutes n'est plus choisi
COLS = ["date", "rang", "sport", "match", "marche", "selection", "cote", "chances", "section", "debut", "choisi_le"]
DEPUIS = "2026-12-24"                   # début de la comparaison des sections
ICONES = {"NBA": "🏀", "LNH": "🏒", "NFL": "🏈"}
AUTRES, ANCIENNE, BOT, INCERTAINS = "👀 Suivis, les autres", "🕰️ Ancienne méthode", "🤖 Paris du bot", "🚑 Joueurs incertains"
MONTRES = 5

CSS = """<style>
.sp{display:flex;justify-content:space-between;align-items:center;gap:12px;background:rgba(127,127,127,.13);border-radius:10px;padding:10px 12px;margin:0 0 7px}
.sp small{display:block;opacity:.7;font-size:.82rem}.sp .d{text-align:right;white-space:nowrap}.sp .d b{font-size:1.1rem}
.sp .g{color:#2ECC8F}.sp .p{color:#FF6B6E}.sp .pq{font-size:.85rem;line-height:1.5;margin-top:4px}
.sp .pq summary{cursor:pointer;opacity:.75}.sp.bloc{display:block}.sp.bloc .h{display:flex;justify-content:space-between;align-items:center;gap:12px}
.sp .etat{font-size:.85rem;font-weight:700;margin-top:6px}</style>"""


def _vir(x: float, n: int = 2) -> str:
    return f"{x:.{n}f}".replace(".", ",")


def _nombre(v) -> float | None:
    x = pd.to_numeric(v, errors="coerce")
    return float(x) if x == x else None


def section(r) -> str | None:
    """La section d'une ligne de bankroll. None = retiré."""
    s = str(r.get("statut") or "")
    if s.startswith("Retiré"):
        return None
    if not s.startswith("Suivi"):
        return BOT
    import ui
    if str(r.get("note") or "") == ui.NOTE_INCERTAIN:
        return INCERTAINS               # 1er janv. : groupe à part, pour ne pas mêler la fiche des « autres »
    return ANCIENNE if str(r.get("methode") or "") == "ancienne" else AUTRES


def resultat(statut) -> str:
    s = str(statut or "")
    return next((x for x in ("Gagné", "Perdu", "Remboursé", "Annulé") if x in s), "En attente")


def _candidat(sport: str, r) -> dict | None:
    import ui
    sec = section(r)
    if sec != {"NBA": ANCIENNE, "LNH": AUTRES}.get(sport) or resultat(r.get("statut")) != "En attente":
        return None
    c, p = ui._decimale(r.get("cote")), _nombre(r.get("p_bot"))
    if c is None or p is None or c < COTE_MIN - 1e-9 or p < CHANCES_MIN - 1e-9:
        return None
    return {"sport": sport, "match": str(r["match"]), "marche": str(r.get("marche") or ""), "selection": str(r["selection"]), "cote": round(c, 4),
            "chances": p, "section": sec}


def choisir(deja: pd.DataFrame, bankrolls: dict, debuts: dict, maintenant: datetime, page: str) -> list[dict]:
    """Les lignes à ajouter à top3.csv. rang 0 = repère : le premier choix du jour a été fait (même s'il n'y avait rien)."""
    jour = maintenant.date().isoformat()
    if jour < DEBUT or maintenant.hour < HEURE:
        return []
    auj = deja[deja["date"].astype(str) == jour] if deja is not None and len(deja) else pd.DataFrame(columns=COLS)
    if auj.empty and page != "NBA":
        return []                       # à 14 h, la page LNH passe avant la page NBA : elle ne choisit pas seule
    note = f"{maintenant:%Y-%m-%d %H:%M}"
    out = [] if len(auj) else [{"date": jour, "rang": 0, "choisi_le": note}]
    pris = auj[pd.to_numeric(auj["rang"]) > 0]
    matchs = set(zip(pris["sport"].astype(str), pris["match"].astype(str)))
    n, cands = len(pris), []
    for sport, b in bankrolls.items():
        if b is None or b.empty or not {"date", "match", "selection", "statut", "cote", "p_bot", "methode"} <= set(b.columns):
            continue
        for r in b[b["date"].astype(str).str[:10] == jour].to_dict("records"):
            c, d = _candidat(sport, r), debuts.get((sport, str(r["match"])))
            if c and d is not None and d > maintenant + MARGE:     # heure inconnue = pas choisi
                cands.append(dict(c, debut=d.isoformat()))
    for c in sorted(cands, key=lambda c: (-c["chances"], -c["cote"], c["match"], c["selection"])):
        if n >= NB:
            break
        if (c["sport"], c["match"]) in matchs:
            continue
        matchs.add((c["sport"], c["match"]))
        n += 1
        out.append({"date": jour, "rang": n, **c, "choisi_le": note})
    return out


def _debuts(jour: str, get_json, nhl: str) -> dict:
    import equipes
    out = {}
    av = equipes.matchs_a_venir(jour, "NBA", get_json)
    for _, m in (av.iterrows() if not av.empty else []):
        out[("NBA", f"{m['vis']} @ {m['dom']}")] = m["debut"]
    for g in (get_json(f"{nhl}/score/{jour}") or {}).get("games", []):
        if g.get("startTimeUTC") and g.get("gameState") in ("FUT", "PRE"):
            out[("LNH", f"{g['awayTeam']['abbrev']} @ {g['homeTeam']['abbrev']}")] = datetime.fromisoformat(g["startTimeUTC"].replace("Z", "+00:00"))
    return out


def noter(gh_lire, gh_ecrire, get_json, nhl: str, maintenant: datetime, page: str) -> bool:
    """Appelé après une page NBA ou LNH, seulement pendant un passage du robot. Ne fait jamais planter la page."""
    import parallele
    try:
        if not parallele.est_robot() or maintenant.hour < HEURE:
            return False
        deja, sha = gh_lire(FICHIER)
        jour = maintenant.date().isoformat()
        if len(deja) and (pd.to_numeric(deja.loc[deja["date"].astype(str) == jour, "rang"]) > 0).sum() >= NB:
            return False
        neuf = choisir(deja, {s: gh_lire(f"bankroll_{s.lower()}.csv")[0] for s in ("NBA", "LNH")}, _debuts(jour, get_json, nhl), maintenant, page)
        if not neuf:
            return False
        tout = pd.concat([deja, pd.DataFrame(neuf, columns=COLS)], ignore_index=True) if len(deja) else pd.DataFrame(neuf, columns=COLS)
        return bool(gh_ecrire(FICHIER, tout, sha))
    except Exception as err:
        print(f"[top 3] {type(err).__name__} : {err}", flush=True)
        return False


def avec_resultats(top: pd.DataFrame, bankrolls: dict) -> pd.DataFrame:
    """Les picks du Top 3 avec leur résultat, lu dans la bankroll (rien n'est recalculé ni réécrit ici)."""
    if top is None or top.empty:
        return pd.DataFrame(columns=COLS + ["res"])
    etat = {}
    for s, b in bankrolls.items():
        for r in (b.to_dict("records") if b is not None and len(b) else []):
            if str(r.get("statut") or "").startswith("Suivi"):
                etat[(s, str(r["date"])[:10], str(r["match"]), str(r["selection"]))] = resultat(r["statut"])
    t = top[pd.to_numeric(top["rang"]) > 0].copy()
    t["res"] = [etat.get((str(r["sport"]), str(r["date"])[:10], str(r["match"]), str(r["selection"])), "En attente") for _, r in t.iterrows()]
    return t


def fiche(res, cotes) -> tuple[int, int, float]:
    """(gagnés, perdus, profit à 10 $ par pari)."""
    g = p = 0
    profit = 0.0
    for r, c in zip(res, cotes):
        if c is None or c != c:
            continue
        if r == "Gagné":
            g, profit = g + 1, profit + 10 * (float(c) - 1)
        elif r == "Perdu":
            p, profit = p + 1, profit - 10
    return g, p, profit


def bilan_sections(bankrolls: dict) -> dict:
    """{(section, sport): (gagnés, perdus, profit)} depuis le 24 déc., à 10 $ fictifs par pari. « Tous » = les trois sports."""
    import ui
    tas: dict = {}
    for s, b in bankrolls.items():
        for r in (b.to_dict("records") if b is not None and len(b) else []):
            sec = section(r)
            if sec and str(r.get("date"))[:10] >= DEPUIS:
                for k in ((sec, s), (sec, "Tous")):
                    tas.setdefault(k, []).append((resultat(r["statut"]), ui._decimale(r.get("cote"))))
    return {k: fiche([x[0] for x in l], [x[1] for x in l]) for k, l in tas.items()}


# ---------------------------------------------------------------- affichage

def _ligne(gauche: str, sous: str, droite: str, sous_d: str, coul: str = "") -> str:
    e = lambda x: html.escape(str(x))
    return (f'<div class="sp"><div><b>{e(gauche)}</b><small>{e(sous)}</small></div><div class="d"><b class="{coul}">{e(droite)}</b>'
            f"<small>{e(sous_d)}</small></div></div>")


def _carte(gauche: str, sous: str, droite: str, sous_d: str, pourquoi: list[str], ouvert: bool = False, etat: str = "", coul: str = "") -> str:
    """Une carte avec ses raisons : visibles (ouvert) ou derrière « Pourquoi ? »."""
    e = lambda x: html.escape(str(x))
    corps = "".join(f"<div>{e(x)}</div>" for x in pourquoi)
    if corps:
        corps = f'<div class="pq">{corps}</div>' if ouvert else f'<details class="pq"><summary>Pourquoi ?</summary>{corps}</details>'
    return (f'<div class="sp bloc"><div class="h"><div><b>{e(gauche)}</b><small>{e(sous)}</small></div><div class="d"><b>{e(droite)}</b>'
            f"<small>{e(sous_d)}</small></div></div>{corps}" + (f'<div class="etat {coul}">{e(etat)}</div>' if etat else "") + "</div>")


def _pourquoi(pq: dict, r: dict, p: float, c: float) -> list[str]:
    import raisons
    try:
        return raisons.phrases(pq.get((str(r["date"])[:10], str(r["match"]), str(r["selection"])), {}), p, c, selection=str(r["selection"]))
    except Exception as err:
        print(f"[raisons] {type(err).__name__} : {err}", flush=True)
        return []


def cartes_bot(bk: pd.DataFrame, pq: dict) -> None:
    """Basket : les paris du bot pas encore réglés, puis ceux qui attendent parce que le joueur est incertain."""
    import ui
    l, pris, d = [], set(), bk.to_dict("records") if bk is not None and len(bk) else []
    for etat, coul, garder in (("✅ Pari fictif placé", "g", lambda r: str(r.get("statut")) == "En attente"),
                               ("⏳ Joueur incertain : pas de pari pour l'instant", "", lambda r: str(r.get("statut")) == "Suivi" and section(r) == INCERTAINS)):
        k = []
        for r in d:
            c, p = ui._decimale(r.get("cote")), _nombre(r.get("p_bot"))
            if not garder(r) or not c or not p or (str(r["match"]), str(r["selection"])) in pris or ("modele" in r and str(r["modele"]) != ui.MODELE):
                continue
            pris.add((str(r["match"]), str(r["selection"])))
            maj = str(pq.get((str(r["date"])[:10], str(r["match"]), str(r["selection"])), {}).get("statut_maj") or "")
            fin = ("🚑 Absent : remboursé s'il ne joue pas", "p") if maj.startswith("absent") and str(r["statut"]) == "En attente" else (etat, coul)
            k.append((-p, _carte(ui.texte_pari(r.get("marche", ""), r["selection"]), f"{r['match']} · {p:.0%} de chances", _vir(c),
                                 f"min. {_vir(cote_minimale(p, c))}", _pourquoi(pq, r, p, c), True, *fin)))
        l += [x for _, x in sorted(k)]
    if l:
        _montrer(l)
    else:
        st.caption("Aucun pari à venir pour l'instant. Le bot choisit vers 14 h.")


def _montrer(lignes: list[str]) -> None:
    st.markdown(CSS + "".join(lignes), unsafe_allow_html=True)


def _fiche_ligne(nom: str, sous: str, f: tuple[int, int, float]) -> str:
    import ui
    g, p, x = f
    return _ligne(nom, sous, ui._argent(x, True), f"{g}-{p}", "g" if x > 0 else "p" if x < 0 else "")


def cote_minimale(p: float, cote: float) -> float:
    """3 % d'avantage, ou le juste prix pour un pari suivi qui n'avait pas 3 %. Arrondie vers le haut."""
    import math
    return math.ceil(round((1.03 if p * cote >= 1.03 - 1e-6 else 1.0) / p * 100, 6)) / 100


def page_top3(gh_lire, jour: str) -> None:
    """En haut de chaque page : le Top 3 du jour et sa fiche."""
    import ui
    try:
        top, _ = gh_lire(FICHIER)
        t = avec_resultats(top, {s: gh_lire(f"bankroll_{s.lower()}.csv")[0] for s in ("NBA", "LNH")} if len(top) else {})
        g, p, x = fiche(t["res"], t["cote"])
        st.markdown("#### 🏆 Top 3 du jour")
        d = t[t["date"].astype(str) == jour].sort_values("rang") if len(t) else t
        if len(d):
            sym = {"Gagné": "✅ ", "Perdu": "❌ ", "Remboursé": "↩️ ", "Annulé": "↩️ "}
            import raisons
            pq = raisons.index(gh_lire(raisons.FICHIER)[0])
            _montrer([_carte(f"{sym.get(r['res'], '')}{ICONES.get(r['sport'], '')} {ui.texte_pari(r['marche'], r['selection'])}",
                             f"{r['match']} · {pd.Timestamp(r['debut']).tz_convert('America/Toronto'):%H h %M} · {float(r['chances']):.0%} de chances",
                             _vir(float(r["cote"])), f"min. {_vir(cote_minimale(float(r['chances']), float(r['cote'])))}",
                             _pourquoi(pq, r, float(r["chances"]), float(r["cote"])) if r["sport"] == "NBA" else []) for _, r in d.iterrows()])
        elif len(top) and (top["date"].astype(str) == jour).any():
            st.caption("Aucun pick ne passe la règle aujourd'hui pour l'instant. Les prochains passages du robot peuvent encore en ajouter.")
        else:
            st.caption("Il sort au passage de 14 h, les jours où des picks passent la règle.")
        st.caption(f"Fiche depuis le 1er janvier : **{g}-{p}** ({ui._argent(x, True)} à 10 $ fictifs par pari). En test : vérifie les blessures et la cote, "
                   "et suis-le sans argent réel jusqu'au 18 janvier.")
    except Exception as err:                # ne doit jamais faire planter la page
        print(f"[top 3] affichage {type(err).__name__} : {err}", flush=True)


def cartes_suivis(bk: pd.DataFrame, sport: str, pq: dict | None = None) -> None:
    """Sous les paris du bot : « Suivis, les autres », puis « Ancienne méthode » au basket seulement. Du plus probable au moins probable."""
    import ui
    att = [r for r in (bk.to_dict("records") if bk is not None and len(bk) else []) if str(r.get("statut")) == "Suivi"]
    for sec, texte in [(AUTRES, "Pinnacle les trouve bons ou presque, mais le bot ne les a pas misés.")] + (
            [(ANCIENNE, "Nos stats et le marché mélangés.")] if sport == "NBA" else []):
        l = []
        for r in att:
            c, p = ui._decimale(r.get("cote")), _nombre(r.get("p_bot"))
            if section(r) == sec and c and p:
                l.append((p, _carte(ui.texte_pari(r.get("marche", ""), r["selection"]), f"{r['match']} · {p:.0%} de chances", _vir(c),
                                    f"min. {_vir(cote_minimale(p, c))}", _pourquoi(pq or {}, r, p, c) if sport == "NBA" else [])))
        l.sort(key=lambda x: -x[0])
        st.markdown(f"#### {sec} ({len(l)})")
        if not l:
            st.caption("Aucun à venir pour l'instant.")
            continue
        st.caption(texte + " Du plus probable au moins probable. Sous la cote minimale : on passe.")
        _montrer([x for _, x in l[:MONTRES]])
        if len(l) > MONTRES:
            with st.expander(f"Voir les {len(l) - MONTRES} autres"):
                _montrer([x for _, x in l[MONTRES:]])


def page_bilan(gh_lire, depart: float, soldes: dict) -> None:
    """Le Bilan court : le Top 3, une ligne par section, « les autres » par sport, puis la bankroll du bot."""
    import ui
    bks = {s: gh_lire(f"bankroll_{s.lower()}.csv")[0] for s in ("NBA", "LNH", "NFL")}
    f, zero = bilan_sections(bks), (0, 0, 0.0)
    t = avec_resultats(gh_lire(FICHIER)[0], bks)
    st.markdown("#### 🏆 Top 3 du jour")
    st.caption("10 $ fictifs par pari, depuis le 1er janvier.")
    _montrer([_fiche_ligne("Top 3 du jour", "basket et hockey", fiche(t["res"], t["cote"]))])
    st.markdown("#### ⚖️ Les 3 sections")
    st.caption("10 $ fictifs par pari, depuis le 24 décembre. Il faut des centaines de paris avant de conclure.")
    _montrer([_fiche_ligne(AUTRES, "tous les sports", f.get((AUTRES, "Tous"), zero)), _fiche_ligne(ANCIENNE, "basket", f.get((ANCIENNE, "NBA"), zero)),
              _fiche_ligne(BOT, "tous les sports", f.get((BOT, "Tous"), zero))])
    st.markdown(f"#### {AUTRES}, par sport")
    _montrer([_fiche_ligne(n, "", f.get((AUTRES, s), zero)) for n, s in (("🏒 Hockey", "LNH"), ("🏈 Football", "NFL"), ("🏀 Basket", "NBA"))])
    st.markdown("#### 🏦 Bankroll du bot")
    st.caption(f"Départ : {ui._argent(depart)} par sport, le 21 décembre.")
    ui.stats([(s, ui._argent(v), ui.VERT if v > depart else ui.ROUGE if v < depart else None) for s, v in soldes.items()])
    st.caption("Caché, mais toujours noté par le robot : Meilleur prix, Bonnes chances, ancienne méthode au hockey et au football, UFC. "
               "Tout reste dans « Détails avancés » et dans l'onglet « Plus » de chaque sport.")
