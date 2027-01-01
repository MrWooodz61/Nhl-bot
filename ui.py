"""Look « app de paris » (vert foncé + jaune), simple à lire : un pick = une carte = une décision."""
from __future__ import annotations

import html
import re

import numpy as np
import pandas as pd
import streamlit as st

VERT_FONCE, VERT, JAUNE, ROUGE = "#126E51", "#14A06F", "#FFDF1B", "#E5484D"
FOND, CARTE, CASE, GRIS = "#1B1D1F", "#26292C", "#33373B", "#9BA1A6"

CSS = f"""
<style>
.stApp {{ background:{FOND}; color:#F2F2F2; }}
.block-container {{ padding-top:.6rem; padding-bottom:4rem; max-width:720px; }}
header[data-testid="stHeader"] {{ background:transparent; }}

/* En-tête vert */
.entete {{ background:linear-gradient(90deg,{VERT_FONCE},#0E5A42); border-radius:14px; padding:12px 16px;
          display:flex; justify-content:space-between; align-items:center; margin:2.2rem 0 .7rem; }}
.entete .logo {{ font-size:1.4rem; font-weight:900; color:#fff; letter-spacing:-.02em; }}
.entete .logo span {{ color:{JAUNE}; }}
.entete .date {{ color:#D7F2E6; font-size:.75rem; text-align:right; line-height:1.3; }}

/* Choix du sport et onglets en jaune */
[data-testid="stButtonGroup"] button {{ border-radius:999px !important; }}
[data-testid="stButtonGroup"] button[aria-checked="true"] {{ background:{JAUNE} !important; border-color:{JAUNE} !important; }}
[data-testid="stButtonGroup"] button[aria-checked="true"] p {{ color:#111 !important; font-weight:800; }}
[data-testid="stTab"][aria-selected="true"] p {{ color:{JAUNE} !important; font-weight:800; }}
[data-baseweb="tab-highlight"] {{ background-color:{JAUNE} !important; }}
[data-testid="stBaseButton-secondary"] {{ background:{CASE} !important; border:none !important; }}
[data-testid="stExpander"] details {{ background:{CARTE}; border:none !important; border-radius:12px; }}

/* Cartes de picks */
.carte {{ background:{CARTE}; border-radius:14px; margin:0 0 12px; overflow:hidden; }}
.carte .bande {{ background:#30343A; padding:8px 14px; display:flex; justify-content:space-between;
                font-size:.78rem; color:{GRIS}; }}
.carte .bande b {{ color:#F2F2F2; font-weight:700; }}
.carte .corps {{ padding:12px 14px 14px; }}
.verdict {{ display:inline-block; font-size:.72rem; font-weight:900; letter-spacing:.06em; padding:3px 10px;
           border-radius:6px; margin-bottom:8px; }}
.verdict.go {{ background:{VERT}; color:#fff; }}
.verdict.non {{ background:{ROUGE}; color:#fff; }}
.verdict.info {{ background:{CASE}; color:{GRIS}; }}
.pari {{ font-size:1.3rem; font-weight:900; color:#fff; line-height:1.2; }}
.explic {{ font-size:.8rem; color:{GRIS}; margin:2px 0 12px; }}
.cotes {{ display:flex; gap:8px; }}
.btn {{ flex:1; background:{CASE}; border-radius:8px; padding:8px 6px; text-align:center; }}
.btn .lbl {{ font-size:.66rem; color:{GRIS}; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.btn .val {{ font-size:1.15rem; font-weight:900; color:{JAUNE}; }}
.btn.ok {{ background:{VERT}; }} .btn.ok .val, .btn.ok .lbl {{ color:#fff; }}
.btn.ko {{ outline:2px solid {ROUGE}; }}
.pied {{ display:flex; justify-content:space-between; margin-top:10px; font-size:.75rem; color:{GRIS}; }}
.pied b {{ color:{JAUNE}; }}
.alerte {{ margin-top:8px; font-size:.75rem; color:{JAUNE}; }}
.attenue {{ opacity:.55; }}

.bandeau {{ background:{CARTE}; border-radius:12px; padding:9px 12px; color:{GRIS}; font-size:.78rem; margin:.2rem 0 .8rem; }}
.vide {{ background:{CARTE}; border-radius:14px; padding:18px; text-align:center; color:{GRIS}; margin-bottom:12px; }}
.vide b {{ color:#fff; display:block; font-size:1.05rem; margin-bottom:4px; }}
.stats {{ display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin-bottom:12px; }}
.stat {{ background:{CARTE}; border-radius:12px; padding:10px 12px; }}
.stat .lbl {{ font-size:.66rem; color:{GRIS}; text-transform:uppercase; letter-spacing:.05em; }}
.stat .val {{ font-size:1.1rem; font-weight:900; }}
</style>
"""

# Exportés pour app.py / nfl.py
VERT_TXT, ROUGE_TXT = "#3DDC97", ROUGE


VALEUR_UNITE = 10.0      # 1 unité = 1 % de la bankroll de départ (1000 $)
UNITE_MIN, UNITE_MAX = 0.5, 3.0


def unites(p: float, cote_us: float) -> float:
    """Taille de la mise en unités : quart de Kelly, arrondi au 0.5, entre 0.5 et 3 unités."""
    try:
        d = 1 + 100 / -cote_us if cote_us < 0 else 1 + cote_us / 100
        f = (p * d - 1) / (d - 1)          # fraction de Kelly
    except (TypeError, ZeroDivisionError):
        return UNITE_MIN
    if p * d - 1 > 0.12:                   # « edge trop beau » : probablement une erreur, mise minimale
        return UNITE_MIN
    plafond = 1.0 if p * d - 1 > 0.08 else UNITE_MAX   # gros écart avec le marché = prudence
    u = round(f / 4 * 100 * 2) / 2         # quart de Kelly, en % de bankroll = unités
    return float(min(plafond, max(UNITE_MIN, u)))


MISE_FIXE_U = 1.0        # 24 déc. (accord de Jérémy) : même mise pour chaque prop choisie par Pinnacle


def unites_de(r) -> float:
    """Mise en unités d'un candidat. Prop choisie par Pinnacle : toujours 1 u, parce que le quart de Kelly mise plus gros là où
    l'avantage affiché est le plus souvent exagéré (298 props rejouées : +174 $ à mise fixe, +137 $ avec le quart de Kelly).
    Tout le reste : quart de Kelly, comme avant."""
    if str(r.get("juge") or "") == "pinnacle":
        return MISE_FIXE_U
    return unites(float(r["p_bot"]), float(r["Cote"]))


def fmt_u(u) -> str:
    u = float(u)
    return f"{u:g} unité{'s' if u > 1 else ''}"


# Sites où on ne peut pas parier au Québec (bourses, marchés de prédiction, fantasy) : leurs prix sont ignorés
SITES_IGNORES = ("kalshi", "polymarket", "prophet", "novig", "sporttrade", "betfair", "matchbook", "smarkets",
                 "prizepicks", "underdog", "sleeper", "dabble", "betr", "_za", "_au")
ECART_MAX = 0.04   # une cote qui s'éloigne de plus de 4 points de % du consensus est probablement périmée


def nettoyer_cotes(df: pd.DataFrame, cles: list[str], cols=("cote",)) -> pd.DataFrame:
    """Retire les sites ignorés et les cotes aberrantes (souvent périmées) qui créent de faux « edge trop beau »."""
    if df is None or df.empty or "book" not in df:
        return df
    # 23 déc. : même résultat, mais calculé en bloc (15 matchs NBA = des centaines de milliers de cotes)
    ignores = {b for b in df["book"].astype(str).unique() if any(x in b.lower() for x in SITES_IGNORES)}
    df = df[~df["book"].astype(str).isin(ignores)].copy()
    if df.empty:
        return df
    cles = [k for k in cles if k in df]
    groupe = df.groupby([df[k].astype(str) for k in cles], sort=False).ngroup()
    for col in cols:
        c = pd.to_numeric(df[col]).astype(float)
        p = pd.Series(np.where(c < 0, -c / (-c + 100), 100 / (c + 100)), index=df.index).where(c.notna())
        g = p.groupby(groupe)
        med, n = g.transform("median"), g.transform("count")
        df.loc[(n >= 3) & ((p - med).abs() > ECART_MAX), col] = np.nan
    return df.dropna(subset=list(cols), how="all")


MARGE_TYPIQUE = 0.045    # marge habituelle d'un site comme bet365 sur un pari à deux issues


def _dec_vers_us(d: float) -> int:
    return int(round((d - 1) * 100)) if d >= 2 else int(round(-100 / (d - 1)))


def sur_mon_site(cand: pd.DataFrame, mon_site) -> pd.DataFrame:
    """L'avantage ne se calcule plus avec la meilleure cote de tous les sites (19 déc.) : un seul site
    en retard donnait de faux avantages de 10 % que tu ne peux pas jouer.
    - Cote de ton site dans les données : on l'utilise.
    - Sinon (PropLine n'a pas bet365) : on prend une cote TYPIQUE = probabilité du marché + marge
      habituelle de 4,5 %. C'est à peu près ce que bet365 offre ; la carte te dit la cote minimale à exiger."""
    if cand is None or cand.empty or "p_marche" not in cand:
        return cand
    c = cand.copy()
    if "Cote mon site" not in c:
        c["Cote mon site"] = np.nan
    a_site = pd.to_numeric(c["Cote mon site"], errors="coerce")
    typique = [_dec_vers_us(1 / min(0.99, max(0.01, float(p) * (1 + MARGE_TYPIQUE)))) for p in c["p_marche"]]
    # Jamais une cote « typique » meilleure que la meilleure cote réellement offerte (marchés à un seul côté)
    meilleure = pd.to_numeric(c["Cote"], errors="coerce")
    dec = lambda x: 1 + 100 / -x if x < 0 else 1 + x / 100
    typique = [t if pd.isna(b) or dec(t) <= dec(b) else int(b) for t, b in zip(typique, meilleure)]
    c["Cote"] = [int(a) if pd.notna(a) else t for a, t in zip(a_site, typique)]
    c["Book"] = [mon_site if pd.notna(a) else f"{mon_site or 'site'} (cote typique)" for a in a_site]
    return c


BONUS_POIDS_EQUIPE = 0.10   # 20 déc. : modèle d'équipe amélioré (xG, EPA, absents) -> 10 % de poids de plus
EXTRA_ESTIMEE = 0.02   # 20 déc. : cote bet365 seulement estimée (« cote typique ») -> on exige 2 % de plus


# Mode strict (exigé en phase 3, confirmé dans l'audit final) : AUCUNE mise sans vraie cote bet365.
# « A » = strict (défaut). « B » = cotes estimées permises (+2 % pour les props), seulement si le secret MODE_COTES = "B".
MODE_COTES = "A"


def mode_cotes() -> str:
    try:
        m = str(st.secrets.get("MODE_COTES", MODE_COTES)).strip().upper()
    except Exception:
        m = MODE_COTES
    return m if m in ("A", "B") else MODE_COTES


def seuils_edge(cand: pd.DataFrame, base) -> pd.Series:
    """Avantage minimum de chaque pari : 3 % avec la vraie cote bet365, 5 % si la cote est seulement estimée."""
    b = pd.Series(base, index=cand.index, dtype=float) if not isinstance(base, pd.Series) else base.astype(float)
    estimee = cand["Book"].astype(str).str.contains("cote typique", regex=False) if "Book" in cand else False
    if mode_cotes() == "A":                 # mode strict : une cote estimée ne passe jamais (seuil + 100 %)
        return b + np.where(estimee, 1.0, 0.0)
    # 20 déc. : pour les paris de MATCH, la cote estimée est fiable (des dizaines de sites la donnent) :
    # le 2 % de plus ne s'applique qu'aux props (sinon presque aucun pari d'équipe ne passait)
    if "type" in cand:
        estimee = estimee & (cand["type"].astype(str) == "prop")
    return b + np.where(estimee, EXTRA_ESTIMEE, 0.0)


def seuil_affiche(edge_min: float) -> float:
    """Avantage minimum pour la « cote minimum » de la carte. En mode strict, une cote estimée reçoit +100 % pour ne
    jamais être misée : ce n'est pas un vrai seuil (23 déc. : la carte disait 4,13 au lieu de 2,10)."""
    return edge_min - 1.0 if edge_min >= 1.0 else edge_min


_CHRONO = {"t": None, "nom": None}


def etape(nom: str) -> None:
    """Écrit dans le log combien de temps a pris l'étape précédente (pour trouver ce qui est lent)."""
    import time as _t
    maintenant = _t.time()
    if _CHRONO["t"] is not None and _CHRONO["nom"]:
        print(f"[chrono] {_CHRONO['nom']} : {maintenant - _CHRONO['t']:.1f} s", flush=True)
    _CHRONO["t"], _CHRONO["nom"] = maintenant, nom


def style():
    st.markdown(CSS, unsafe_allow_html=True)


def entete(date_txt: str):
    st.markdown(f"""<div class="entete"><div class="logo">Bot<span>Paris</span></div>
<div class="date">{html.escape(date_txt)}<br>Argent fictif · pas un conseil financier</div></div>""",
                unsafe_allow_html=True)


def heure_analyse(tz) -> None:
    from datetime import datetime
    import parallele
    n = parallele.restantes()
    if n is not None and not parallele.quota_epuise():
        couleur = "🟢" if n > 300 else "🟡" if n > 100 else "🔴"
        st.caption(f"{couleur} Requêtes PropLine restantes aujourd'hui : **{n}** sur 1000 "
                   "(le forfait revient à 19 h).")
    if parallele.quota_epuise():
        st.warning("⚠️ Le forfait gratuit PropLine (1000 requêtes par jour) est épuisé : certaines cotes manquent. "
                   "Il revient à 19 h (minuit UTC).")
    age = parallele.age_cotes()
    vieilles = parallele.cotes_vieilles()
    if vieilles:
        st.warning(f"⏳ Certaines cotes datent de {vieilles:.0f} min : la mise à jour se fait en arrière-plan. "
                   "Les picks ne sont pas jouables et ta bankroll ne change pas tant qu'elles ne sont pas fraîches. "
                   "Recharge la page dans 1-2 minutes.")
    elif age is not None:
        st.caption(f"💱 Cotes reçues il y a {age / 60:.0f} min.")
    st.caption(f"🔄 Dernière analyse : {datetime.now(tz):%H:%M}. Le bot refait l'analyse tout seul jusqu'au début "
               "de chaque match (gardiens, quarts, blessés, cotes). Ouvre l'app 15-30 min avant le match "
               "pour la version finale : c'est elle qui compte dans ta bankroll.")


# 22 déc. : plafonds d'ARGENT, par sport. Un bon pari au-dessus du plafond est quand même noté et réglé (NOTE_PLAFOND),
# sans mise : la prise de données n'est pas réduite. Règles de prudence, pas des valeurs validées.
PLAFOND_JOUR = 0.05       # 5 % de la bankroll du sport, sur tous les matchs d'un même jour (réglés ou non)
PLAFOND_MATCH = 0.02      # 2 % sur un même match, paris additionnés sans rabais
PLAFOND_PINNACLE = 0.40   # 24 déc. (demande de Jérémy) : props NBA et NFL choisies par Pinnacle = pas de plafond de match ni de 5 %.
#                           Juste un frein de sécurité si quelque chose brise (plus grosse journée d'oct. à déc. : 31 %)
BANKROLL_SPORT = 1000.0
NOTE_PLAFOND = "bon pari, pas misé : au-dessus du plafond"
FICHIERS_BANKROLL = ("bankroll_lnh.csv", "bankroll_nfl.csv", "bankroll_nba.csv", "bankroll_ufc.csv")


_DIFFEREES: dict = {}


def _session() -> str:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx().session_id
    except Exception:
        return "?"


_VIDES: dict = {}      # session -> place du message « Le marché est juste »


def cartes_differees(top: pd.DataFrame, mon_site, col_quand: str, icone: str) -> None:
    """Réserve la place des cartes. Elles sont dessinées après la bankroll, pour afficher
    la mise vraiment enregistrée (après les limites par match et totale)."""
    # 20 déc. : même en mode lecture (Jérémy, Gab), on montre aussi les picks DÉJÀ pris par le robot
    # (ta bankroll), pas seulement ceux de la dernière analyse
    _DIFFEREES[_session()] = (st.container(), top, mon_site, col_quand, icone)


def figer(garder: pd.DataFrame, ouv: pd.DataFrame) -> pd.DataFrame:
    """24 déc. (accord de Jérémy) : la carte d'un pari déjà pris garde les chiffres du moment où le bot a misé. Avant, elle était
    recalculée après coup (souvent avec l'ancienne méthode) et disait « pas de mise » pour un pari pourtant bon. Affichage seulement."""
    pris = {(str(r["match"]), str(r["selection"])): r for _, r in ouv.iterrows()}
    out = []
    for _, r in garder.iterrows():
        r, b = r.copy(), pris[(str(r["Match"]), str(r["Sélection"]))]
        notes = [n for n in str(r.get("Note") or "").split(" · ") if n and n != "nan"]
        # « pas de mise : … » parle de MAINTENANT, pas du moment où le pari a été pris
        r["Note"] = " · ".join(n for n in notes if not n.startswith("pas de mise"))
        r["pris_a"], r["Cote"] = str(b.get("ajoute_le") or "")[11:16], b["cote"]
        for col, de in (("p_bot", "p_bot"), ("p_marche", "p_marche"), ("Edge", "edge")):
            if pd.notna(b.get(de)):
                r[col] = float(b[de])
        r["juge"] = "pinnacle" if str(b.get("methode") or "") in ("pinnacle", "les deux") else ""
        seuil = seuil_affiche(float(r["edge_min"])) if pd.notna(r.get("edge_min")) else 0.03
        r["Cote min."] = _dec_vers_us((1 + seuil) / float(r["p_bot"])) if float(r["p_bot"]) > 0 else r.get("Cote min.")
        out.append(r)
    return pd.DataFrame(out)


def afficher_cartes_differees(bk: pd.DataFrame, cand: pd.DataFrame | None = None) -> None:
    d = _DIFFEREES.pop(_session(), None)
    if d is None:
        return
    zone, top, mon_site, col_quand, icone = d
    top = top.copy()
    # Picks déjà dans ta bankroll, encore presque aussi bons : ils restent affichés (pas de va-et-vient)
    if cand is not None and not cand.empty and bk is not None and len(bk) and "statut" in bk:
        ouv = bk[bk["statut"] == "En attente"]
        if "modele" in ouv:
            ouv = ouv[ouv["modele"].astype(str) == MODELE]
        deja = set(zip(ouv["match"].astype(str), ouv["selection"].astype(str)))
        dans_top = set(zip(top["Match"].astype(str), top["Sélection"].astype(str))) if not top.empty else set()
        garder = cand[[(str(m), str(s)) in deja and (str(m), str(s)) not in dans_top
                       for m, s in zip(cand["Match"], cand["Sélection"])]]
        if len(garder):
            top = pd.concat([top, figer(garder, ouv)], ignore_index=True)
    # Paris déjà pris par le robot qui ne sont pas dans l'analyse affichée (ex. cotes pas encore rechargées) :
    # on les montre quand même, pour que tu voies TOUS tes paris en cours
    restants = pd.DataFrame()
    if bk is not None and len(bk) and {"match", "selection", "statut"} <= set(bk.columns):
        ouv = bk[(bk["statut"] == "En attente")]
        if "modele" in ouv:
            ouv = ouv[ouv["modele"].astype(str) == MODELE]
        montres = set(zip(top["Match"].astype(str), top["Sélection"].astype(str))) if not top.empty else set()
        restants = ouv[[(str(m), str(s)) not in montres for m, s in zip(ouv["match"], ouv["selection"])]]
    if len(restants) or not top.empty:
        aucun_autre_pari()
    if len(restants):
        with zone:
            st.markdown(f"**📌 Tes paris en cours ({len(restants)})** · pris par le robot, gardés à leur cote")
            for _, r in restants.iterrows():
                carte_resultat(r, icone)
    if top.empty:
        return
    if bk is not None and len(bk) and {"match", "selection", "mise", "statut"} <= set(bk.columns):
        ouv = bk[bk["statut"] == "En attente"]
        mises = {(str(m), str(s)): float(x) for m, s, x in zip(ouv["match"], ouv["selection"], ouv["mise"])}
        top["mise_bk"] = [mises.get((str(m), str(s)), 0.0) for m, s in zip(top["Match"], top["Sélection"])]
    with zone:
        cartes_par_type(top, mon_site, col_quand, icone)


MAX_PICKS_MATCH = 2   # picks misés par match


def joueur_de(sel) -> str:
    """Nom du joueur d'un pari de prop (« J.K. Dobbins · plus de 0.5 attrapés » -> « jkdobbins »), sinon ''."""
    import re
    s = str(sel or "")
    m = re.split(r" · | (?:plus|moins) de | (?:ne )?marque ", s, maxsplit=1)
    if len(m) < 2:
        return ""
    return "".join(c for c in m[0].lower() if c.isalpha())


def base_plafond(bk: pd.DataFrame, jour: str) -> float:
    """La plus petite de la bankroll de départ et de celle au début du jour (paris des jours d'avant, réglés). Fixe
    toute la journée : gagner à 19 h ne permet pas de miser plus à 21 h."""
    b = depuis_v2(bk)
    if b is None or b.empty or not {"date", "statut", "gain"} <= set(b.columns):
        return BANKROLL_SPORT
    avant = b[(b["date"].astype(str).str[:10] < str(jour)[:10]) & b["statut"].isin(["Gagné", "Perdu", "Remboursé"])]
    return max(0.0, min(BANKROLL_SPORT, BANKROLL_SPORT + float(pd.to_numeric(avant["gain"], errors="coerce").fillna(0).sum())))


SPORTS_AVEC_PLAFONDS = ("bankroll_lnh.csv",)     # 24 déc. : LNH, le test n'est pas encore prouvé : les plafonds restent, même pour Pinnacle


def limiter_mises(bk: pd.DataFrame, ajouts: list[dict], fichier: str | None = None) -> tuple[list[dict], list[dict]]:
    """(paris misés, bons paris au-dessus d'une limite). Du meilleur au moins bon : la mise est réduite, puis le pari est
    seulement suivi, quand le plafond du match ou du jour est atteint. Tout ce qui a été misé ce jour-là compte, même
    déjà réglé."""
    pris = bk[bk["statut"].isin(["En attente", "Gagné", "Perdu", "Remboursé"])] if len(bk) and "statut" in bk else bk.iloc[0:0]
    if len(pris) and "modele" in pris:
        pris = pris[pris["modele"].astype(str) == MODELE]    # nouveau départ : l'ancien ne bloque rien
    m_jour, m_match, n_match, joueurs = {}, {}, {}, set()
    def compter(j, m, sel, mise):
        m_jour[j] = m_jour.get(j, 0.0) + mise
        m_match[(j, m)] = m_match.get((j, m), 0.0) + mise
        n_match[(j, m)] = n_match.get((j, m), 0) + 1
        if joueur_de(sel):
            joueurs.add((j, m, joueur_de(sel)))
    libre = lambda d: fichier not in SPORTS_AVEC_PLAFONDS and str(d.get("methode") or "") in ("pinnacle", "les deux")
    m_libre: dict = {}
    for r in pris.to_dict("records"):
        if libre(r):                    # comptées à part : elles ne prennent pas la place des paris de match
            m_libre[str(r.get("date", ""))[:10]] = m_libre.get(str(r.get("date", ""))[:10], 0.0) + float(r.get("mise") or 0)
            if joueur_de(r["selection"]):
                joueurs.add((str(r.get("date", ""))[:10], str(r["match"]), joueur_de(r["selection"])))
            continue
        compter(str(r.get("date", ""))[:10], str(r["match"]), r["selection"], float(r.get("mise") or 0))
    garde, hors, pas = [], [], UNITE_MIN * VALEUR_UNITE
    for d in ajouts:
        j, m, jr = str(d.get("date", ""))[:10], str(d["match"]), joueur_de(d.get("selection", ""))
        base = base_plafond(bk, j)
        if libre(d):
            mise = float(d.get("mise") or 0)
            if (jr and (j, m, jr) in joueurs) or mise < pas or m_libre.get(j, 0.0) + mise > PLAFOND_PINNACLE * base + 1e-9:
                hors.append(d)
                continue
            garde.append({**d, "mise": mise})
            m_libre[j] = m_libre.get(j, 0.0) + mise
            joueurs.add((j, m, jr))
            continue
        reste = min(PLAFOND_JOUR * base - m_jour.get(j, 0.0), PLAFOND_MATCH * base - m_match.get((j, m), 0.0))
        mise = int((min(float(d.get("mise") or 0), reste) + 1e-9) / pas) * pas      # arrondi au 0.5 u inférieur
        if n_match.get((j, m), 0) >= MAX_PICKS_MATCH or (jr and (j, m, jr) in joueurs) or mise < pas:
            hors.append(d)
            continue
        garde.append({**d, "mise": float(mise)})
        compter(j, m, d.get("selection", ""), mise)
    return garde, hors


MODELE = "v3"   # 20 déc. : nouveau départ (5 picks/jour, 2/match, 5 % si cote estimée). Avant, v2 = 19 déc. : cote typique, bornes à ±20 pts du marché, totaux d'équipe ignorés
SUIVIS_PAR_JOUR = 5   # paris « proches » suivis par sport et par jour (pas misés, juste pour voir)


def paris_proches(cand: pd.DataFrame, top: pd.DataFrame, edge_max: float) -> pd.DataFrame:
    """Les meilleurs paris que le bot n'a PAS choisis (avantage un peu trop petit)."""
    if cand is None or cand.empty or "Edge" not in cand:
        return pd.DataFrame()
    c = cand[(cand["Edge"] > -0.03) & (cand["Edge"] <= edge_max)]
    if top is not None and not top.empty:
        pris = set(zip(top["Match"].astype(str), top["Sélection"].astype(str)))
        # 25 déc. : tableau de vrai/faux (une liste vide faisait perdre toutes les colonnes quand aucun pari n'est proche)
        c = c[np.array([(str(m), str(s)) not in pris for m, s in zip(c["Match"], c["Sélection"])], dtype=bool)]
    c = c.assign(_cle=c["Sélection"].astype(str).str.lower().str.split().str.join(" "))
    return c.sort_values("Edge", ascending=False).drop_duplicates(["Match", "_cle"]).drop(columns="_cle").head(SUIVIS_PAR_JOUR)


VERSION_CODE = "4.3"     # 27 déc. : le robot attend les nouvelles cotes au lieu de ne rien noter. 4.1 (25 déc.) : lecture 1 h 15 avant les matchs NBA et LNH de l'après-midi. 4.0 (25 déc.) : paris de match suivis, jamais misés, modèle à 0 %. 3.9 (24 déc.) : Pinnacle décide aussi des props NFL et LNH (3.8 : mise fixe de 1 u ; 3.7 : Pinnacle décide en NBA, juge.py)


def champs_suivi(r) -> dict:
    """21 déc. : enregistré avec chaque pari et suivi pour pouvoir juger les seuils plus tard (par tranche
    d'avantage, par source de cote). Ne change AUCUNE décision. Les anciennes lignes restent vides."""
    def _f(k):
        try:
            v = float(r.get(k))
            return round(v, 4) if v == v else None
        except (TypeError, ValueError):
            return None
    book = str(r.get("Book", "") or "")
    return {"p_marche": _f("p_marche"), "p_bot": _f("p_bot"), "edge": _f("Edge"),
            "source_cote": "estimée" if "cote typique" in book else ("bet365" if "bet365" in book.lower() else book or None),
            "version_code": VERSION_CODE, "lu_bet365": r.get("lu_bet365") or None, **_methode(r)}


def _methode(r) -> dict:
    """24 déc., props NBA : qui a choisi ce pari (« pinnacle », « ancienne », ou « les deux » si les deux le prenaient)."""
    j = str(r.get("juge") or "")
    if j not in ("pinnacle", "ancienne"):
        return {}
    return {"methode": "les deux" if j == "pinnacle" and r.get("_ancienne_bon") in (True, 1) else j}


NOTE_AURAIT = "aurait été misé (cote estimée)"
NOTE_NOUVELLE = "pas misé : nouvelle équipe (moins de 3 matchs)"
NOTE_ANCIENNE = "pas misé : choix de l'ancienne méthode"
NOTE_INCERTAIN = "pas misé : joueur incertain"          # 1er janv. : basket, voir raisons.py
# 25 déc. (demande de Jérémy) : les paris de MATCH (gagnant, écart, total) NBA, NFL et LNH sont suivis, jamais misés.
# Test, janvier à décembre 2026 (NBA et LNH) : avantage de 3 % et plus = 114 paris, 46 % passés, -9 % ; poids du modèle 0 % = le meilleur.
NOTE_MATCH = "pas misé : pari de match, en suivi seulement"


def separer_matchs(cand: pd.DataFrame, ok: pd.DataFrame, a_suivre: pd.DataFrame | None = None) -> pd.DataFrame:
    """Retire les paris de match des paris à miser et marque dans cand (« _match_bon ») le meilleur de chaque match, pour le suivre."""
    m = ok if a_suivre is None else a_suivre
    m = m[m["type"] == "équipe"].sort_values("Edge", ascending=False).drop_duplicates("Match")
    cand["_match_bon"] = cand.index.isin(m.index)
    if "Note" in cand:
        cand["Note"] = [("pari de match : suivi seulement, le bot ne mise pas" + (" · " + str(n) if n else "")) if b else n
                        for n, b in zip(cand["Note"], cand["_match_bon"])]
    return ok[ok["type"] != "équipe"]


def matchs_suivis(cand: pd.DataFrame) -> pd.DataFrame:
    return cand[cand["_match_bon"]].sort_values("Edge", ascending=False) if cand is not None and "_match_bon" in cand else pd.DataFrame()


def auraient_ete_mises(cand: pd.DataFrame, top: pd.DataFrame, cote_min: float, cote_max: float,
                       edge_max: float) -> pd.DataFrame:
    """Mode strict : les paris refusés SEULEMENT parce que la cote bet365 est estimée, mais qui passaient
    toutes les autres règles (edge 3 % ou 5 % pour une prop, max 12 %, bornes de cote, gardiens/blessures).
    Ils sont enregistrés en suivi (jamais comptés dans la bankroll) pour voir ce qu'ils auraient donné."""
    if mode_cotes() != "A" or cand is None or cand.empty or "edge_min" not in cand or "Book" not in cand:
        return pd.DataFrame()
    est = cand["Book"].astype(str).str.contains("cote typique", regex=False)
    prop = cand["type"].astype(str) == "prop" if "type" in cand else pd.Series(False, index=cand.index)
    seuil_b = cand["edge_min"] - 1.0 + np.where(prop, EXTRA_ESTIMEE, 0.0)     # le seuil du mode B
    exclu = cand["_exclu"].astype(bool) if "_exclu" in cand else pd.Series(False, index=cand.index)
    c = cand[est & (cand["Cote"] >= cote_min) & (cand["Cote"] <= cote_max) & (cand["Edge"] >= seuil_b)
             & (cand["Edge"] <= edge_max) & ~exclu]
    if top is not None and not top.empty and not c.empty:
        pris = set(zip(top["Match"].astype(str), top["Sélection"].astype(str)))
        c = c[[(str(m), str(x)) not in pris for m, x in zip(c["Match"], c["Sélection"])]]
    if c.empty:
        return c
    c = c.sort_values("Edge", ascending=False)
    if "type" in c:                      # mêmes règles que les vrais paris : 1 pari de match par match, 1 prop par joueur
        eq = c[c["type"].astype(str) != "prop"].drop_duplicates("Match")
        pr = c[c["type"].astype(str) == "prop"]
        pr = pr.drop_duplicates("joueur") if "joueur" in pr else pr
        c = pd.concat([eq, pr]).sort_values("Edge", ascending=False)
    else:
        c = c.drop_duplicates("Match")
    return c


def ajouter_suivis(bk: pd.DataFrame, suivis: list[dict], encore_modifiable,
                   auraient: list[dict] | None = None, nouvelles: list[dict] | None = None,
                   anciennes: list[dict] | None = None, matchs: list[dict] | None = None,
                   incertains: list[dict] | None = None) -> tuple[pd.DataFrame, bool]:
    """Ajoute les paris proches avec le statut « Suivi » : 1 u fictive, comptée NULLE PART dans ta bankroll.
    Ils sont réglés comme les autres, pour voir s'ils auraient passé."""
    import parallele
    if parallele.lecture_seule() or parallele.cotes_vieilles() or not (suivis or auraient or nouvelles or anciennes or matchs or incertains):
        return bk, False
    jour = _maintenant()[:10]
    deja = {(str(m), " ".join(str(s).lower().split())) for m, s in zip(bk["match"], bk["selection"])} if len(bk) else set()
    n_jour = int((bk["statut"].astype(str).str.startswith("Suivi") & (bk.get("modele", pd.Series("", index=bk.index)).astype(str) == MODELE)
                  & (bk.get("note", pd.Series("", index=bk.index)).astype(str).isin([NOTE_AURAIT, NOTE_PLAFOND, NOTE_NOUVELLE, NOTE_ANCIENNE, NOTE_MATCH, NOTE_INCERTAIN]) == False)  # noqa: E712
                  & (bk.get("ajoute_le", pd.Series("", index=bk.index)).astype(str).str.startswith(jour))).sum()) \
        if len(bk) else 0
    ajouts = []
    for d, note_ in [(x, NOTE_INCERTAIN) for x in (incertains or [])] + [(x, NOTE_AURAIT) for x in (auraient or [])] + [(x, NOTE_NOUVELLE) for x in (nouvelles or [])] \
            + [(x, NOTE_ANCIENNE) for x in (anciennes or [])] + [(dict(x, mise=float(VALEUR_UNITE)), NOTE_MATCH) for x in (matchs or [])]:   # sans limite par jour ; mise = celle que le bot aurait prise
        cle = (str(d["match"]), " ".join(str(d["selection"]).lower().split()))
        if cle in deja or not encore_modifiable(pd.Series(d)):
            continue
        deja.add(cle)
        ajouts.append(dict(d, statut="Suivi", gain=0.0, ajoute_le=_maintenant(), cote_matin=d.get("cote"),
                           cote_finale=d.get("cote"), note=note_, modele=MODELE))
    n_aur = len(ajouts)
    for d in suivis:
        if n_jour + len(ajouts) - n_aur >= SUIVIS_PAR_JOUR:
            break
        cle = (str(d["match"]), " ".join(str(d["selection"]).lower().split()))
        if cle in deja or not encore_modifiable(pd.Series(d)):
            continue
        deja.add(cle)
        d = dict(d, statut="Suivi", mise=float(VALEUR_UNITE), gain=0.0, ajoute_le=_maintenant(),
                 cote_matin=d.get("cote"), cote_finale=d.get("cote"), note="suivi seulement, pas misé",
                 modele=MODELE)
        ajouts.append(d)
    if not ajouts:
        return bk, False
    return pd.concat([bk, pd.DataFrame(ajouts)], ignore_index=True), True


def cle_ligne(df: pd.DataFrame, dom: str | None = None) -> pd.Series:
    """Clé qui regroupe les DEUX côtés d'une même ligne.
    Totaux : |ligne| (Plus 6.5 / Moins 6.5). Écarts : le handicap du DOMICILE (dom −1.5 et vis +1.5 -> −1.5).
    21 déc. : avant, les écarts étaient groupés par |ligne|, donc « STL −1.5 » (ligne alternative) et
    « FLA −1.5 » formaient un faux marché, ce qui faussait les chances du marché (pari FLA −1.5 du 21 déc.)."""
    pa = df["point"].abs()
    if dom is None or "sel" not in df:
        return pa
    ecart = df["marche"].astype(str) == "spreads"
    signe = np.where(df["sel"].astype(str) == str(dom), 1.0, -1.0)
    return pd.Series(np.where(ecart, df["point"].astype(float) * signe, pa), index=df.index)


def ligne_principale(gm: pd.DataFrame, dom: str | None = None) -> dict:
    """{marché: ligne principale} pour un match. PropLine mélange parfois, sous « totals », le total du
    match, les totaux d'équipe et des lignes alternatives (ex. « Plus de 4.5 » à +336 en LNH).
    La ligne principale = celle offerte des deux côtés par le plus de sites ; à égalité, la plus proche de 50/50."""
    # 23 déc. : un seul passage sur les cotes, au lieu d'un filtre pandas par site et par ligne (très lent en NBA)
    vus: dict = {}                      # marché -> ligne -> site -> {côté: première cote}
    for marche, pa, b, sel, c in zip(gm["marche"], cle_ligne(gm, dom), gm["book"], gm["sel"], gm["cote"]):
        if any(pd.isna(x) for x in (marche, pa, b, sel)):
            continue
        d = vus.setdefault(marche, {}).setdefault(pa, {}).setdefault(b, {})
        if sel not in d or (pd.isna(d[sel]) and not pd.isna(c)):
            d[sel] = c
    out = {}
    for marche in sorted(vus):
        meilleur = None
        for pa in sorted(vus[marche]):
            ecarts = []
            for b in sorted(vus[marche][pa]):
                d = vus[marche][pa][b]
                if len(d) != 2:
                    continue
                p = [(-x / (-x + 100)) if x < 0 else 100 / (x + 100) for x in (float(d[k]) for k in sorted(d))]
                ecarts.append(abs(p[0] / sum(p) - 0.5))
            if not ecarts:
                continue
            cle = (len(ecarts), -float(np.mean(ecarts)))
            if meilleur is None or cle > meilleur[0]:
                meilleur = (cle, pa)
        if meilleur is not None:
            out[marche] = meilleur[1]
    return out


def lignes_principales_props(cp: pd.DataFrame) -> set:
    """{(match, marché, joueur, ligne)} : la ligne principale de chaque joueur. Les sites offrent aussi des
    lignes alternatives (ex. « moins de 2.5 rebonds » à +431) : le bot les comparait mal (faux avantages)."""
    garde = set()
    if cp is None or cp.empty:
        return garde
    imp = lambda x: (-x / (-x + 100)) if x < 0 else 100 / (x + 100)
    vus: dict = {}                      # 23 déc. : un seul passage (même résultat, beaucoup plus rapide)
    for m, mk, j, pt, b, a, z in zip(cp["match"], cp["marche"], cp["joueur"], cp["point"], cp["book"], cp["plus"], cp["moins"]):
        if any(pd.isna(x) for x in (m, mk, j)):
            continue
        d = vus.setdefault((m, mk, j), {})
        if pd.isna(pt):
            continue
        sites, sites2, ecarts = d.setdefault(pt, (set(), set(), []))
        if not pd.isna(b):
            sites.add(b)
        if not pd.isna(a) and not pd.isna(z):
            if not pd.isna(b):
                sites2.add(b)
            pa, pz = imp(float(a)), imp(float(z))
            ecarts.append(abs(pa / (pa + pz) - 0.5))
    for (m, mk, j), lignes in vus.items():
        meilleur = None
        for pt in sorted(lignes):
            sites, sites2, ecarts = lignes[pt]
            # marché à un seul côté (ex. touché) : la ligne la plus offerte
            cle = (1, len(sites2), -float(np.mean(ecarts))) if ecarts else (0, len(sites), 0.0)
            if meilleur is None or cle > meilleur[0]:
                meilleur = (cle, pt)
        if meilleur is not None:
            garde.add((m, mk, j, meilleur[1]))
    return garde


DEPART = "2026-12-21"   # 21 déc. (demande de Jérémy) : nouveau départ à 1000 $. Les paris d'avant vont dans les archives.
# Paris pris avec le bug des écarts (corrigé le 21 déc.) : gardés dans le fichier, mais seulement dans les archives
EXCLUS_DEPART = {("2026-12-21", "STL @ FLA", "FLA -1.5")}


def depuis_v2(bk: pd.DataFrame) -> pd.DataFrame:
    """Nouveau départ à 1000 $ (21 déc.) : seuls les paris du modèle actuel, pris depuis le 21 déc., sont affichés
    et comptés. Les anciens restent dans le fichier GitHub (archives), jamais effacés."""
    if bk is None or bk.empty:
        return bk
    if "modele" not in bk:
        return bk.iloc[0:0]
    garde = bk["modele"].astype(str) == MODELE
    if "date" in bk:
        garde &= bk["date"].astype(str).str[:10] >= DEPART
        if {"match", "selection"} <= set(bk.columns):
            garde &= pd.Series([(str(d)[:10], str(m), str(s)) not in EXCLUS_DEPART
                                for d, m, s in zip(bk["date"], bk["match"], bk["selection"])], index=bk.index)
    return bk[garde]


def sans_suivis(bk: pd.DataFrame) -> pd.DataFrame:
    if bk is None or bk.empty or "statut" not in bk:
        return bk
    return bk[~bk["statut"].astype(str).str.startswith("Suivi")]


def type_pari(m) -> str:
    m = str(m)
    if m in ("Gagnant", "h2h"):
        return "Gagnant"
    if m.startswith("Total") or m == "totals":
        return "Total"
    if m in ("Écart", "Puck line", "spreads"):
        return "Écart / puck line"
    if m == "Rounds":
        return "Rounds (UFC)"
    if m in ("", "nan", "None"):
        return "Autre"
    return "Props"


def bilan_suivis(sv: pd.DataFrame) -> None:
    """Bilan des paris suivis : cette semaine, depuis le début, et par type de pari."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    regles = sv[sv["statut"].isin(["Suivi · Gagné", "Suivi · Perdu"])].copy()
    aur = regles["note"].astype(str) == NOTE_AURAIT if "note" in regles else pd.Series(False, index=regles.index)
    st.markdown("**🔒 Auraient été misés (refusés seulement parce que la cote bet365 était estimée)**")
    a = regles[aur]
    if a.empty:
        st.caption("Aucun réglé pour l'instant.")
    else:
        g, m = a["gain"].astype(float).sum(), a["mise"].astype(float).sum()
        n_g = int((a["statut"] == "Suivi · Gagné").sum())
        stats([("Fiche", f"{n_g}-{len(a) - n_g}", None),
               ("Profit (mises du bot)", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
        st.caption("Cotes estimées, pas de vraies cotes bet365 : la vraie cote aurait pu être différente.")
    regles = regles[~aur]
    inc = regles["note"].astype(str) == NOTE_INCERTAIN if "note" in regles else pd.Series(False, index=regles.index)
    p = regles[inc]
    if len(p):
        g, m, n_g = p["gain"].astype(float).sum(), p["mise"].astype(float).sum(), int((p["statut"] == "Suivi · Gagné").sum())
        st.markdown("**🚑 Joueurs incertains (pas misés)**")
        stats([("Fiche", f"{n_g}-{int((p['statut'] == 'Suivi · Perdu').sum())}", None),
               ("Profit s'ils avaient été misés", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
    regles = regles[~inc]
    plaf = regles["note"].astype(str) == NOTE_PLAFOND if "note" in regles else pd.Series(False, index=regles.index)
    p = regles[plaf]
    if len(p):
        g, m, n_g = p["gain"].astype(float).sum(), p["mise"].astype(float).sum(), int((p["statut"] == "Suivi · Gagné").sum())
        st.markdown("**📏 Bons paris au-dessus du plafond (pas misés)**")
        stats([("Fiche", f"{n_g}-{len(p) - n_g}", None),
               ("Profit s'ils avaient été misés", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
    regles = regles[~plaf]
    nouv = regles["note"].astype(str) == NOTE_NOUVELLE if "note" in regles else pd.Series(False, index=regles.index)
    q = regles[nouv]
    if len(q):
        g, m, n_g = q["gain"].astype(float).sum(), q["mise"].astype(float).sum(), int((q["statut"] == "Suivi · Gagné").sum())
        st.markdown("**🔀 Joueurs avec une nouvelle équipe (pas misés)**")
        stats([("Fiche", f"{n_g}-{len(q) - n_g}", None),
               ("Profit s'ils avaient été misés", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
    regles = regles[~nouv]
    anc = regles["note"].astype(str) == NOTE_ANCIENNE if "note" in regles else pd.Series(False, index=regles.index)
    q = regles[anc]
    if len(q):
        g, m, n_g = q["gain"].astype(float).sum(), q["mise"].astype(float).sum(), int((q["statut"] == "Suivi · Gagné").sum())
        st.markdown("**🕰️ Ancienne méthode (props que Pinnacle n'a pas choisies)**")
        stats([("Fiche", f"{n_g}-{len(q) - n_g}", None),
               ("Profit s'ils avaient été misés", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
    regles = regles[~anc]
    mat = regles["note"].astype(str) == NOTE_MATCH if "note" in regles else pd.Series(False, index=regles.index)
    q = regles[mat]
    if len(q):
        g, m, n_g = q["gain"].astype(float).sum(), q["mise"].astype(float).sum(), int((q["statut"] == "Suivi · Gagné").sum())
        st.markdown("**🏟️ Paris de match (3 % d'avantage et plus, pas misés)**")
        stats([("Fiche", f"{n_g}-{len(q) - n_g}", None),
               ("Profit s'ils avaient été misés", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
    regles = regles[~mat]
    st.markdown("**👀 Paris proches (pas misés)**")
    if regles.empty:
        st.caption("Pas encore de pari suivi réglé : le bilan apparaît après les premiers matchs.")
        return
    auj = datetime.now(ZoneInfo("America/Toronto")).date()
    lundi = (auj - timedelta(days=auj.weekday())).isoformat()

    def ligne(d):
        g = d["gain"].astype(float).sum() if len(d) else 0.0
        m = d["mise"].astype(float).sum() if len(d) else 0.0
        n_g = int((d["statut"] == "Suivi · Gagné").sum())
        return n_g, len(d) - n_g, g, m

    for titre, d in (("Cette semaine", regles[regles["date"].astype(str) >= lundi]), ("Depuis le début", regles)):
        n_g, n_p, g, m = ligne(d)
        stats([(f"{titre} · passés", f"{n_g} sur {n_g + n_p}" + (f" ({n_g / (n_g + n_p):.0%})" if n_g + n_p else ""), None),
               ("Si misé 1 u chacun", f"{g / VALEUR_UNITE:+.1f} u", VERT if g > 0 else ROUGE if g < 0 else None),
               ("ROI", f"{g / m:+.1%}" if m else "—", None)])
    regles["Type"] = regles["marche"].map(type_pari) if "marche" in regles else "Autre"
    lignes = []
    for tp, d in regles.groupby("Type"):
        n_g, n_p, g, m = ligne(d)
        lignes.append({"Type de pari": tp, "Passés": f"{n_g} sur {n_g + n_p}", "Taux": f"{n_g / (n_g + n_p):.0%}",
                       "Si misé 1 u": f"{g / VALEUR_UNITE:+.1f} u", "ROI": f"{g / m:+.1%}" if m else "—"})
    st.markdown("**Quel genre de pari passe le plus**")
    st.dataframe(pd.DataFrame(lignes).sort_values("Type de pari"), hide_index=True, width="stretch")
    st.caption("Le taux seul ne suffit pas : un favori passe souvent mais paie peu. Regarde surtout le ROI, "
               "et attends au moins 30 paris d'un type avant de conclure.")


SUIVIS_MONTRES = 10      # cartes montrées d'abord dans chaque groupe ; les autres sont dans « Voir les … autres »


def groupes_suivis(attente: pd.DataFrame) -> list[tuple[str, str, pd.DataFrame]]:
    """[(titre, explication, paris à venir)] : les sortes de suivis, du plus grand avantage au plus petit."""
    note = attente["note"].astype(str) if "note" in attente else pd.Series("", index=attente.index)
    ordre = pd.to_numeric(attente["edge"], errors="coerce") if "edge" in attente else pd.Series(np.nan, index=attente.index)
    att = attente.assign(_e=ordre).sort_values(["_e", "date"], ascending=[False, True], kind="stable").drop(columns="_e")
    note = note.reindex(att.index)
    plaf, aur, nouv, anc = note == NOTE_PLAFOND, note == NOTE_AURAIT, note == NOTE_NOUVELLE, note == NOTE_ANCIENNE
    mat, inc = note == NOTE_MATCH, note == NOTE_INCERTAIN
    return [("🚑 Joueur incertain", "Un bon prix, mais le joueur n'était pas certain de jouer. Le bot n'a pas misé, et on note ce que ça aurait donné.",
             att[inc]),
            ("📏 Au-dessus du plafond", "Ils passent toutes les règles. Il ne restait juste plus de place dans la limite de "
             "mise du jour ou du match.", att[plaf]),
            ("🔒 Cote estimée", "L'avantage semblait bon, mais le bot n'avait pas la vraie cote bet365. Vérifie-la avant "
             "de t'y fier.", att[aur]),
            ("🔀 Nouvelle équipe", "Le joueur a moins de 3 matchs avec sa nouvelle équipe. Ses stats viennent surtout de "
             "l'ancienne, donc le bot ne mise pas.", att[nouv]),
            ("🕰️ Ancienne méthode", "Le bot les aurait pris avant le 24 décembre. Maintenant Pinnacle décide : il n'est pas "
             "d'accord, il n'a pas cette ligne, ou il est trop tard. On les garde pour comparer les deux méthodes.", att[anc]),
            ("🏟️ Paris de match", "Gagnant, écart ou total avec 3 % d'avantage et plus. Dans nos tests, ils ne gagnent pas assez : "
             "le bot les suit pour voir, mais il mise seulement sur les joueurs.", att[mat]),
            ("👀 Avantage trop petit", "Proches, mais ils ne passent pas les règles. C'est juste pour voir.",
             att[~plaf & ~aur & ~nouv & ~anc & ~mat & ~inc])]


def page_suivis(bk: pd.DataFrame, icone: str) -> None:
    """Onglet 👀 Suivis (23 déc. : les paris à venir sont séparés en groupes, demande de Jérémy)."""
    bandeau("Les paris que le bot n'a pas misés, classés en groupes. Ils ne comptent jamais dans ta bankroll. "
            "Vérifie toujours la cote sur bet365.")
    if bk is None or bk.empty or "statut" not in bk:
        vide("Aucun pari suivi pour l'instant", "Ils apparaissent ici dès la prochaine analyse.")
        return
    sv = bk[bk["statut"].astype(str).str.startswith("Suivi")].copy()
    if sv.empty:
        vide("Aucun pari suivi pour l'instant", "Ils apparaissent ici dès la prochaine analyse.")
        return
    attente = sv[sv["statut"] == "Suivi"]
    st.markdown(f"### À venir ({len(attente)})")
    if attente.empty:
        st.caption("Aucun pour l'instant.")
    for titre, explication_, d in groupes_suivis(attente) if len(attente) else []:
        if d.empty:
            continue
        st.markdown(f"**{titre} ({len(d)})**")
        st.caption(explication_)
        for _, r in d.head(SUIVIS_MONTRES).iterrows():
            carte_resultat(r, icone)
        if len(d) > SUIVIS_MONTRES:
            with st.expander(f"Voir les {len(d) - SUIVIS_MONTRES} autres"):
                for _, r in d.iloc[SUIVIS_MONTRES:].iterrows():
                    carte_resultat(r, icone)
    st.markdown("### Bilan des suivis terminés")
    bilan_suivis(sv)
    finis = sv[sv["statut"] != "Suivi"]
    if len(finis):
        st.markdown(f"**Réglés ({len(finis)})**")
        for _, r in finis.sort_values("date", ascending=False).head(30).iterrows():
            carte_resultat(r, icone)


def _decimale(c) -> float | None:
    try:
        c = float(c)
    except (TypeError, ValueError):
        return None
    if c != c or c == 0:
        return None
    return 1 + c / 100 if c > 0 else 1 + 100 / -c


def _argent(x: float, signe: bool = False) -> str:
    s = f"{x:+,.2f}" if signe else f"{x:,.2f}"
    return s.replace(",", " ").replace(".", ",") + " $"


def tableau_dollars(tout: pd.DataFrame, aujourdhui: str) -> tuple[pd.DataFrame, dict]:
    """21 déc. (demande de Jérémy) : chaque vrai pari en dollars : misé, retour, profit. Sans les suivis ni les
    retirés. Les paris en attente sont montrés avec le retour POSSIBLE, mais ne comptent pas dans le profit."""
    if tout is None or tout.empty or "statut" not in tout:
        return pd.DataFrame(), {}
    t = tout[~tout["statut"].astype(str).str.startswith(("Suivi", "Retiré"))].copy()
    lignes = []
    for _, r in t.iterrows():
        st_ = str(r["statut"])
        mise = float(r.get("mise") or 0.0)
        dec = _decimale(r.get("cote"))
        gain = float(r.get("gain") or 0.0) if str(r.get("gain")) != "nan" else 0.0
        if st_ == "Gagné":
            res, retour, profit = "✅ Gagné", mise + gain, gain
        elif st_ == "Perdu":
            res, retour, profit = "❌ Perdu", 0.0, -mise
        elif st_ == "Remboursé":
            res, retour, profit = "↩️ Remboursé", mise, 0.0
        else:
            res, retour, profit = "⏳ En attente", None, None
        sport = str(r.get("sport", "") or "")
        lignes.append({"Date": str(r.get("date", ""))[:10], "Sport": sport,
                       "Pari": f"{sport[:2].strip()} {r.get('match', '')} · {texte_pari(r.get('marche', ''), r.get('selection', ''))}".strip(),
                       "Cote": f"{dec:.2f}".replace(".", ",") if dec else "—", "Misé": mise, "Résultat": res,
                       "Retour": retour, "Profit": profit,
                       "Si ça passe": round(mise * dec, 2) if (res == "⏳ En attente" and dec) else None})
    df = pd.DataFrame(lignes)
    if df.empty:
        return df, {}
    regle = df[df["Profit"].notna()]
    att = df[df["Résultat"] == "⏳ En attente"]
    tot = {"mise": float(regle["Misé"].sum()), "retour": float(regle["Retour"].sum()),
           "profit": float(regle["Profit"].sum()), "n_regle": len(regle),
           "en_jeu": float(att["Misé"].sum()), "possible": float(att["Si ça passe"].fillna(0).sum()), "n_att": len(att)}
    return df.sort_values(["Date"], ascending=False, kind="stable"), tot


def bankrolls(df: pd.DataFrame, sports: list[str], depart: float) -> list[tuple[str, float, float]]:
    """(sport, bankroll actuelle, variation) : départ + profit des paris RÉGLÉS de ce sport."""
    out = []
    for s in sports:
        p = float(df.loc[(df["Sport"] == s) & df["Profit"].notna(), "Profit"].sum()) if not df.empty else 0.0
        out.append((s, depart + p, p))
    return out


def contre_pinnacle(paris: pd.DataFrame, clo: pd.DataFrame) -> list[dict]:
    """24 déc., le test des pros : cote prise × chances selon la DERNIÈRE cote de Pinnacle − 1. Une ligne par sport, puis le total, pour les
    paris misés et pour les props choisies par Pinnacle (misées ou suivies). « bas / haut » : intervalle à 95 %."""
    if paris is None or paris.empty or clo is None or clo.empty or not {"sport", "date", "match", "selection", "p_pinnacle"} <= set(clo.columns):
        return []
    k = lambda d, s: list(zip(s, d["date"].astype(str).str[:10], d["match"].astype(str), d["selection"].astype(str)))
    p = pd.to_numeric(clo["p_pinnacle"], errors="coerce")
    prix = {a: float(b) for a, b in zip(k(clo, clo["sport"].astype(str)), p) if b == b}
    d = paris.assign(_p=[prix.get(x) for x in k(paris, paris["sport"].astype(str).str.split().str[-1])]).dropna(subset=["_p", "cote"])
    d = d[~d["statut"].astype(str).str.startswith("Retiré")]
    if d.empty:
        return []
    d = d.assign(_v=[pf * _dec(c) - 1 for pf, c in zip(d["_p"], d["cote"])], _sp=d["sport"].astype(str))
    mise = ~d["statut"].astype(str).str.startswith("Suivi")
    choix = d["methode"].astype(str).isin(["pinnacle", "les deux"]) if "methode" in d else pd.Series(False, index=d.index)
    out = []
    for groupe, g in (("Misés", d[mise]), ("Choisis par Pinnacle", d[choix])):
        for nom, x in [(s, g[g["_sp"] == s]) for s in dict.fromkeys(g["_sp"])] + [("Tous", g)]:
            if len(x) and not (nom == "Tous" and g["_sp"].nunique() < 2):
                m, e = float(x["_v"].mean()), 1.96 * float(x["_v"].std(ddof=1)) / len(x) ** 0.5 if len(x) > 1 else float("nan")
                out.append({"groupe": groupe, "sport": nom, "n": len(x), "moyenne": m, "bas": m - e, "haut": m + e, "mieux": int((x["_v"] > 0).sum())})
    return out


def verdict_pinnacle(r: dict) -> str:
    if r["n"] < 100:
        return "⏳ Trop tôt (il en faut 100)"
    return "✅ Bon signe" if r["bas"] > 0 else "❌ Mauvais signe" if r["haut"] < 0 else "🤷 Pas clair"


def afficher_contre_pinnacle(paris: pd.DataFrame, clo: pd.DataFrame) -> None:
    st.markdown("### 🎯 Contre Pinnacle : le test des pros")
    l = contre_pinnacle(paris, clo)
    if not l:
        st.caption("Pas encore de pari comparé. Chaque matin, les paris de la veille sont comparés à la dernière cote de Pinnacle.")
        return
    pc = lambda v: "—" if v != v else f"{v:+.1%}".replace(".", ",")
    st.dataframe(pd.DataFrame([{"Paris": f"{r['groupe']} · {r['sport']}", "Avantage": pc(r["moyenne"]), "Entre": f"{pc(r['bas'])} et {pc(r['haut'])}",
                                "Nombre": r["n"], "Verdict": verdict_pinnacle(r)} for r in l]), hide_index=True, width="stretch")
    st.caption("Positif = le bot a pris une meilleure cote que le juste prix final de Pinnacle, le site le plus précis. C'est ce que les pros "
               "regardent : ça répond bien plus vite que les gains et les pertes.")


def bilan_methodes(bankrolls_: dict, listes: dict, clo: pd.DataFrame) -> list[dict]:
    """27 déc. (demande de Jérémy) : toutes les méthodes côte à côte, à 10 $ fictifs par pari. « Double accord » = les paris du bot où la
    moyenne des autres sites voit aussi un avantage. C'est un tri de paris déjà notés : aucune mise, aucune requête et aucun pari de plus."""
    prix = {}
    if clo is not None and not clo.empty and {"sport", "date", "match", "selection", "p_pinnacle"} <= set(clo.columns):
        for r in clo.to_dict("records"):
            p = pd.to_numeric(r["p_pinnacle"], errors="coerce")
            if p == p:
                prix[(str(r["sport"]), str(r["date"])[:10], str(r["match"]), str(r["selection"]))] = float(p)
    g: dict = {n: [] for n in ("🤖 Paris du bot", "🤝 Double accord", "👀 Proches des règles", "🕰️ Ancienne méthode", "🎯 Bonnes chances", "💰 Meilleur prix")}

    def ranger(sp, r, noms):
        d, st_ = _decimale(r.get("cote")), str(r.get("statut") or "")
        if d is None or st_.startswith("Retiré"):
            return
        p = prix.get((sp, str(r.get("date"))[:10], str(r.get("match")), str(r.get("selection"))))
        x = {"g": 1 if "Gagné" in st_ else 0 if "Perdu" in st_ else None, "d": d, "v": None if p is None else p * d - 1}
        for n in noms:
            g[n].append(x)

    for sp, b in (bankrolls_ or {}).items():
        if b is None or b.empty or not {"methode", "statut", "cote"} <= set(b.columns):
            continue
        for r in b.to_dict("records"):
            m, suivi = str(r.get("methode") or ""), str(r.get("statut") or "").startswith("Suivi")
            if suivi and str(r.get("note") or "") == NOTE_INCERTAIN:
                continue                                  # 1er janv. : groupe à part (page des suivis)
            if m == "ancienne" and suivi:
                ranger(sp, r, ["🕰️ Ancienne méthode"])
            elif m in ("pinnacle", "les deux") and suivi:
                ranger(sp, r, ["👀 Proches des règles"])
            elif m in ("pinnacle", "les deux"):
                pm, pb, d = (pd.to_numeric(r.get("p_marche"), errors="coerce"), pd.to_numeric(r.get("p_bot"), errors="coerce"), _decimale(r.get("cote")))
                # p_marche égal à p_bot : aucun autre site n'avait cette ligne, donc personne pour confirmer
                accord = d is not None and pm == pm and pb == pb and abs(pm - pb) > 1e-9 and pm * d > 1
                ranger(sp, r, ["🤖 Paris du bot"] + (["🤝 Double accord"] if accord else []))
    for sp, b in (listes or {}).items():
        if b is None or b.empty or "liste" not in b:
            continue
        for r in b.to_dict("records"):
            n = {"chances": "🎯 Bonnes chances", "prix": "💰 Meilleur prix"}.get(str(r.get("liste")))
            if n:
                ranger(sp, r, [n])
    out = []
    for n, l in g.items():
        fini, v = [x for x in l if x["g"] is not None], [x["v"] for x in l if x["v"] is not None]
        if l:
            out.append({"methode": n, "gagnes": sum(x["g"] for x in fini), "perdus": sum(1 - x["g"] for x in fini),
                        "profit": sum(10 * (x["d"] - 1) if x["g"] else -10 for x in fini), "avantage": float(np.mean(v)) if v else None, "n": len(v)})
    return out


def afficher_methodes(bankrolls_: dict, listes: dict, clo: pd.DataFrame) -> None:
    l = bilan_methodes(bankrolls_, listes, clo)
    if not l:
        return
    st.markdown("### ⚖️ Quelle méthode marche le mieux ?")
    st.dataframe(pd.DataFrame([{"Méthode": r["methode"], "Avantage": "—" if r["avantage"] is None else f"{r['avantage']:+.1%}".replace(".", ","),
                                "Comparés": r["n"], "Fiche": f"{r['gagnes']}-{r['perdus']}", "Résultat": _argent(r["profit"], True)} for r in l]),
                 hide_index=True, width="stretch")
    st.caption("**Avantage** = la cote prise comparée au juste prix final de Pinnacle. C'est la colonne la plus fiable, mais il faut environ 100 paris "
               "comparés avant de juger. Les paris du jour sont comparés le lendemain matin. **Résultat** : à 10 $ fictifs par pari, depuis le 24 déc. "
               "**Double accord** : les paris du bot où les autres sites voient aussi un avantage.")


def paris_en_dollars(tout: pd.DataFrame, aujourdhui: str, bankroll_depart: float | None = None,
                     sports: list[str] | None = None) -> None:
    """Section « Mes paris en dollars » du Bilan, avec la bankroll de chaque sport en haut."""
    df, _ = tableau_dollars(tout, aujourdhui)
    if bankroll_depart is not None and sports:
        st.markdown("### 🏦 Ma bankroll")
        br = bankrolls(df, sports, bankroll_depart)
        stats([(s, _argent(v), VERT if p > 0 else ROUGE if p < 0 else None) for s, v, p in br])
        tot_v, tot_p = sum(v for _, v, _ in br), sum(p for _, _, p in br)
        stats([(f"Total des {len(br)} sports (départ {_argent(bankroll_depart * len(br))})", _argent(tot_v),
                VERT if tot_p > 0 else ROUGE if tot_p < 0 else None)])
        st.caption(f"Chaque sport a commencé à {_argent(bankroll_depart)} le 21 déc. Seuls les paris réglés comptent.")
    st.markdown("### 💵 Mes paris en dollars")
    if df.empty:
        st.caption("Aucun pari pour l'instant.")
        return
    c1, c2 = st.columns(2)
    periode = c1.selectbox("Période", ["Depuis le début", "Cette semaine", "Aujourd'hui"], key="dollars_periode")
    sports = ["Tous les sports"] + sorted(df["Sport"].dropna().unique().tolist())
    choix = c2.selectbox("Sport", sports, key="dollars_sport")
    j = pd.to_datetime(aujourdhui)
    d = pd.to_datetime(df["Date"], errors="coerce")
    if periode == "Aujourd'hui":
        df = df[d.dt.date == j.date()]
    elif periode == "Cette semaine":
        df = df[d >= j - pd.Timedelta(days=6)]
    if choix != "Tous les sports":
        df = df[df["Sport"] == choix]
    if df.empty:
        st.caption("Aucun pari pour cette période.")
        return
    regle = df[df["Profit"].notna()]
    p = float(regle["Profit"].sum())
    stats([("Total misé", _argent(float(regle["Misé"].sum())), None),
           ("Total reçu", _argent(float(regle["Retour"].sum())), None),
           ("Profit net", _argent(p, True), VERT if p > 0 else ROUGE if p < 0 else None)])
    att = df[df["Résultat"] == "⏳ En attente"]
    if len(att):
        st.caption(f"⏳ {len(att)} pari(s) en attente : {_argent(float(att['Misé'].sum()))} en jeu, jusqu'à "
                   f"{_argent(float(att['Si ça passe'].fillna(0).sum()))} à recevoir si tout passe "
                   "(pas compté dans le profit tant que ce n'est pas réglé).")
    vue = df.assign(**{
        "Misé": df["Misé"].map(_argent),
        "Retour": [(_argent(r) if r == r and r is not None else (f"({_argent(s)} si ça passe)" if s == s and s is not None else "—"))
                   for r, s in zip(df["Retour"], df["Si ça passe"])],
        "Profit": [(_argent(x, True) if x == x and x is not None else "—") for x in df["Profit"]]})
    st.dataframe(vue.rename(columns={"Retour": "Reçu"})[["Date", "Pari", "Cote", "Misé", "Résultat", "Reçu", "Profit"]],
                 hide_index=True, width="stretch")
    st.caption("✅ gagné · ❌ perdu · ⏳ en attente · ↩️ remboursé. Reçu = ce que bet365 te remet (ta mise + le gain). "
               "Profit = reçu − mise. Argent fictif.")


def tableau_matchs(cand: pd.DataFrame, top: pd.DataFrame) -> dict:
    """21 déc. (demande de Jérémy) : pour chaque match, toutes les cotes des paris de MATCH (vainqueur, total,
    écart / puck line) avec les chances du bot et l'avantage, même quand le bot ne mise pas. Affichage seulement."""
    if cand is None or cand.empty or "type" not in cand:
        return {}
    eq = cand[cand["type"].astype(str) != "prop"].copy()
    if eq.empty:
        return {}
    pris = set(zip(top["Match"].astype(str), top["Sélection"].astype(str))) if top is not None and not top.empty else set()
    ordre = {"Gagnant": 0, "Vainqueur": 0, "Total": 1, "Écart": 2, "Puck line": 2}
    out = {}
    for m, g in eq.groupby("Match", sort=False):
        lignes = []
        for _, r in g.sort_values("Marché", key=lambda s: s.map(lambda x: ordre.get(str(x), 3))).iterrows():
            e = float(r.get("Edge")) if r.get("Edge") == r.get("Edge") else None
            est = "cote typique" in str(r.get("Book", ""))
            if (str(r["Match"]), str(r["Sélection"])) in pris:
                etat = "✅ misé"
            elif r.get("_match_bon") in (True, 1):
                etat = "🏟️ suivi"
            elif e is not None and e >= 0.01:
                etat = "👀 proche"
            else:
                etat = ""
            dec = _decimale(r.get("Cote"))
            lignes.append({"Pari": f"{r['Marché']} · {r['Sélection']}",
                           "Cote bet365": (f"{dec:.2f}".replace(".", ",") if dec else "—") + (" (estimée)" if est else ""),
                           "Chances du bot": f"{float(r['p_bot']):.0%}" if r.get("p_bot") == r.get("p_bot") else "—",
                           "Avantage": f"{e:+.1%}".replace(".", ",") if e is not None else "—", "": etat})
        out[str(m)] = pd.DataFrame(lignes)
    return out


def matchs_plat(cand: pd.DataFrame, top: pd.DataFrame, entetes: dict | None, heures: dict | None,
                jour: str) -> pd.DataFrame:
    """Le tableau des matchs à plat (une ligne par pari), pour le sauvegarder et l'afficher en mode lecture."""
    rows = []
    for m, df in tableau_matchs(cand, top).items():
        for _, r in df.iterrows():
            rows.append({"jour": jour, "match": m, "heure": str((heures or {}).get(m, "")),
                         "entete": str((entetes or {}).get(m, "") or ""), "pari": r["Pari"], "cote": r["Cote bet365"],
                         "chances": r["Chances du bot"], "avantage": r["Avantage"], "etat": r[""]})
    return pd.DataFrame(rows)


def afficher_matchs(plat: pd.DataFrame, sport: str | None = None) -> None:
    import fiches
    for m, g in plat.groupby("match", sort=False):
        h = str(g["heure"].iloc[0] or "")
        st.markdown(f"<b>{fiches.match_html(sport, m)}</b>" + (f" · {html.escape(h)}" if h and h != "nan" else ""),
                    unsafe_allow_html=True)
        e = str(g["entete"].iloc[0] or "")
        if e and e != "nan":
            st.caption(e)
        st.dataframe(g.rename(columns={"pari": "Pari", "cote": "Cote bet365", "chances": "Chances du bot",
                                       "avantage": "Avantage", "etat": ""})[
                         ["Pari", "Cote bet365", "Chances du bot", "Avantage", ""]].fillna(""),
                     hide_index=True, width="stretch")


def onglet_matchs(cand: pd.DataFrame, top: pd.DataFrame, entetes: dict | None = None, heures: dict | None = None,
                  gh_lire=None, gh_ecrire=None, fichier: str | None = None, jour: str = "") -> None:
    """Onglet « 📋 Matchs ». Le robot sauvegarde le tableau à chaque passage (fichier sur la branche donnees) :
    en mode lecture (téléphone), l'app n'a pas de cotes et affiche donc la dernière version sauvegardée."""
    bandeau("Toutes les cotes des paris de match (vainqueur, total, écart), même quand le bot ne mise pas. "
            "🏟️ = 3 % d'avantage ou plus, suivi mais pas misé · 👀 = proche (1 à 3 %).")
    import parallele
    plat = matchs_plat(cand, top, entetes, heures, jour)
    maj = None
    if fichier and gh_lire:
        try:
            if not plat.empty and not parallele.lecture_seule() and gh_ecrire:
                anc, sha = gh_lire(fichier)
                cols = list(plat.columns)
                pareil = (not anc.empty and set(cols) <= set(anc.columns)
                          and anc[cols].astype(str).reset_index(drop=True).equals(plat[cols].astype(str).reset_index(drop=True)))
                if not pareil:
                    gh_ecrire(fichier, plat.assign(maj=_maintenant()[11:16]), sha)
            elif plat.empty:
                anc, _ = gh_lire(fichier)
                if not anc.empty and "jour" in anc and (anc["jour"].astype(str) == jour).any():
                    plat = anc[anc["jour"].astype(str) == jour]
                    maj = str(plat["maj"].iloc[0]) if "maj" in plat else None
        except Exception as err:
            print(f"[matchs] {fichier} : {err}", flush=True)
    if plat.empty:
        vide("Pas de cotes de match", "Les cotes ne sont pas encore sorties, ou les matchs ont commencé.")
        return
    afficher_matchs(plat, next((x for x in ("NBA", "NFL", "LNH") if x.lower() in str(fichier or "").lower()), None))
    st.caption((f"Analyse du robot de {maj}. " if maj else "") +
               "Chances du bot = les chances du marché (moyenne des sites et Pinnacle). Avantage = chances × cote − 1. "
               "Une cote « estimée » n'est pas une vraie cote bet365 : le bot ne mise pas dessus.")


def historique_par_jour(tout: pd.DataFrame) -> None:
    """📅 Tous tes paris d'une journée : une section par sport, puis le total de la journée."""
    if tout is None or tout.empty or "statut" not in tout:
        return
    vrais = tout[tout["statut"].isin(["En attente", "Gagné", "Perdu", "Remboursé"])].copy()
    if vrais.empty:
        return
    jours = sorted(set(vrais["date"].astype(str)), reverse=True)
    st.markdown("**📅 Historique par jour**")
    jour = st.selectbox("Journée", jours, index=0, key="histo_jour", label_visibility="collapsed")
    d = vrais[vrais["date"].astype(str) == jour]
    total_g, total_m, n_g, n_p, n_att = 0.0, 0.0, 0, 0, 0
    for sport, ds in d.groupby("sport", sort=False):
        lignes = []
        for _, r in ds.iterrows():
            stt = str(r["statut"])
            mise = float(r.get("mise") or 0)
            gain = float(r.get("gain") or 0)
            lignes.append({"Type": type_pari(r.get("marche", "")),
                           "Pari": f"{r.get('match', '')} · {texte_pari(r.get('marche', ''), r.get('selection', ''))}",
                           "Cote": us(r.get("cote")), "Mise": f"{mise / VALEUR_UNITE:g} u ({mise:.0f} $)",
                           "Résultat": {"Gagné": "✅ Gagné", "Perdu": "❌ Perdu", "Remboursé": "↩ Remboursé"}.get(stt, "⏳ En attente"),
                           "Profit": f"{gain:+.2f} $ ({gain / VALEUR_UNITE:+.2f} u)" if stt != "En attente" else "—"})
        regles = ds[ds["statut"].isin(["Gagné", "Perdu", "Remboursé"])]
        g = regles["gain"].astype(float).sum() if len(regles) else 0.0
        m = ds.loc[ds["statut"].isin(["Gagné", "Perdu"]), "mise"].astype(float).sum()
        ng, np_ = int((ds["statut"] == "Gagné").sum()), int((ds["statut"] == "Perdu").sum())
        na = int((ds["statut"] == "En attente").sum())
        total_g, total_m, n_g, n_p, n_att = total_g + g, total_m + m, n_g + ng, n_p + np_, n_att + na
        st.markdown(f"**{sport}** · {ng}-{np_}" + (f" · {na} en attente" if na else "")
                    + f" · profit **{g:+.2f} $** ({g / VALEUR_UNITE:+.2f} u)")
        st.dataframe(pd.DataFrame(lignes), hide_index=True, width="stretch")
    stats([("Profit de la journée", f"{total_g:+.2f} $ ({total_g / VALEUR_UNITE:+.2f} u)",
            VERT if total_g > 0 else ROUGE if total_g < 0 else None),
           ("Fiche", f"{n_g}-{n_p}" + (f" · {n_att} en attente" if n_att else ""), None),
           ("ROI du jour", f"{total_g / total_m:+.1%}" if total_m else "—", None)])
    st.caption("Tous sports ensemble. Les paris retirés et les paris suivis (pas misés) ne sont pas comptés ici.")


def statut_regle(avant: str, res: str) -> str:
    """Un pari suivi garde son étiquette : « Suivi · Gagné », jamais compté dans la bankroll."""
    return f"Suivi · {res}" if str(avant) == "Suivi" else res


def _maintenant() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/Toronto")).strftime("%Y-%m-%d %H:%M")


MARGE_MAINTIEN = 0.02   # un pick déjà donné reste tant que son avantage ne tombe pas 2 points sous le minimum


AGE_MAX_BET365 = 30    # minutes. Règle de prudence, pas un seuil validé


ECART_MAX_MARCHE = 0.08   # 22 déc. : une cote bet365 qui paie 8 % de plus que la moyenne des sites est sûrement fausse


def cote_trop_belle(cote, p_marche) -> bool:
    """Cote bet365 trop haute par rapport aux autres sites : vieux prix ou mauvais marché (Graves, 3,10 reçu, 2,60 en
    vrai). Règle de prudence, pas un seuil validé."""
    try:
        c, p = float(cote), float(p_marche)
    except (TypeError, ValueError):
        return False
    if c != c or p != p or abs(c) < 100:
        return False
    return p * (1 + (c / 100 if c > 0 else 100 / -c)) - 1 > ECART_MAX_MARCHE


def cote_perimee(cand: pd.DataFrame, age: float | None) -> pd.Series:
    """Vrai pour un pari dont la vraie cote bet365 a plus de AGE_MAX_BET365 minutes, une heure inconnue, ou un prix
    trop loin des autres sites."""
    trop_vieille = age is None or not 0 <= age <= AGE_MAX_BET365
    belle = pd.Series([cote_trop_belle(c, p) for c, p in zip(cand["Cote"], cand["p_marche"])]
                      if {"Cote", "p_marche"} <= set(cand) else False, index=cand.index, dtype=bool)
    return cand["Book"].astype(str).str.lower().eq("bet365") & (belle | trop_vieille)


def prix_verifiable(d: dict, maintenant=None) -> bool:
    """Barrière à l'enregistrement : un pari doit avoir une VRAIE cote bet365, lue il y a 30 minutes ou moins, avec une
    heure valide. Estimée, absente, mal identifiée, sans heure, invalide ou future : refus."""
    if str(d.get("source_cote") or "") != "bet365" or cote_trop_belle(d.get("cote"), d.get("p_marche")):
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        cote = float(d.get("cote"))
        lu = datetime.fromisoformat(str(d.get("lu_bet365")))
        age = ((maintenant or datetime.now(ZoneInfo("America/Toronto"))) - lu).total_seconds() / 60
    except (TypeError, ValueError):
        return False
    return cote == cote and abs(cote) >= 100 and 0 <= age <= AGE_MAX_BET365


PAUSE_MISES = False    # True = aucun nouveau pari, dans aucun sport (22 déc. : levée avec l'accord de Jérémy)


_REFUS_PAUSE: dict = {}      # (session, sport) -> candidats refusés par la pause à ce passage
COLS_REFUS = ["passage", "sport", "heure", "match", "marche", "selection", "point", "cote", "source", "p_marche", "p_bot",
              "edge", "raison"]


def appliquer_pause(top: pd.DataFrame, sport: str = "") -> pd.DataFrame:
    """Barrière 1 : en pause, aucun candidat retenu, dans aucun sport. Les refusés sont gardés pour le journal. Les
    paris déjà pris, les suivis, les règlements et la CLV continuent normalement."""
    if not PAUSE_MISES or top is None:
        return top
    _REFUS_PAUSE[(_session(), sport)] = top.copy()
    return top.iloc[0:0]


def sans_nouveaux_paris(avant: pd.DataFrame, apres: pd.DataFrame) -> pd.DataFrame:
    """Barrière 3, au moment de l'écriture : enlève tout pari (autre que Suivi ou Retiré) absent du fichier déjà
    enregistré. Un pari déjà enregistré peut être réglé, jamais bloqué."""
    if apres is None or apres.empty or "statut" not in apres:
        return apres
    def cles(df):
        a = df[~df["statut"].astype(str).str.startswith(("Suivi", "Retiré"))] if len(df) and "statut" in df else df.iloc[0:0]
        if a.empty:
            return pd.Series(dtype=object)
        c = a[["date", "match", "selection"]].astype(str).agg("|".join, axis=1)
        return c + "|" + c.groupby(c).cumcount().astype(str)       # le même pari en double compte aussi
    connus = set(cles(avant)) if avant is not None and len(avant) else set()
    nouveaux = cles(apres)
    bloques = nouveaux.index[~nouveaux.isin(connus)]
    if len(bloques):
        print(f"[pause] {len(bloques)} nouveau(x) pari(s) bloqué(s) à l'écriture", flush=True)
    return apres.drop(index=bloques)


def fusionner(base: pd.DataFrame, distant: pd.DataFrame, nous: pd.DataFrame) -> pd.DataFrame:
    """Deux passages ont écrit en même temps. base = ce que nous avions lu, distant = ce que l'autre a écrit, nous = notre
    version. On part de la version de l'autre et on y ajoute SEULEMENT nos changements : aucune ligne n'est perdue."""
    def indexe(df):
        if df is None or df.empty:
            return {}
        c = df[["date", "match", "selection"]].astype(str).agg("|".join, axis=1)
        suivi = df["statut"].astype(str).str.startswith("Suivi").map({True: "|S", False: "|P"})
        c = c + suivi
        return dict(zip(c + "|" + c.groupby(c).cumcount().astype(str), df.to_dict("records")))
    egal = lambda a, b: a is not None and b is not None and all(
        str(a.get(k)) == str(b.get(k)) or (pd.isna(a.get(k)) and pd.isna(b.get(k))) for k in set(a) | set(b))
    B, D, N = indexe(base), indexe(distant), indexe(nous)
    ouvert = lambda r: str(r.get("statut")) in ("En attente", "Suivi")
    out = dict(D)
    for k, r in N.items():
        if k not in D:
            if k not in B:
                out[k] = r                          # notre nouveau pari
        elif not egal(r, B.get(k)) and (egal(D[k], B.get(k)) or (ouvert(D[k]) and not ouvert(r))):
            out[k] = r                              # nous l'avons changé (réglé, par exemple), pas l'autre
    cols = list(dict.fromkeys(list(distant.columns if distant is not None else []) + list(nous.columns)))
    return pd.DataFrame(list(out.values()), columns=cols)


def noter_refus(sport: str, gh_lire, gh_ecrire, maintenant) -> bool:
    """Journal d'observation : les candidats refusés par la pause, sans limite de nombre. Un numéro par passage."""
    top = _REFUS_PAUSE.pop((_session(), sport), None)
    if not PAUSE_MISES or top is None or top.empty:
        return False
    try:
        passage = f"{maintenant:%Y%m%d-%H%M%S}-{sport}"
        col = lambda c: top[c] if c in top else None
        neuf = pd.DataFrame({"match": col("Match"), "marche": col("Marché"), "selection": col("Sélection"), "point": col("point"),
                             "cote": col("Cote"), "source": col("Book"), "p_marche": col("p_marche"), "p_bot": col("p_bot"),
                             "edge": col("Edge")}, index=top.index)
        neuf = neuf.assign(passage=passage, sport=sport, heure=f"{maintenant:%Y-%m-%d %H:%M}", raison="pause")[COLS_REFUS]
        fichier = f"refus_pause_{maintenant:%Y-%m-%d}.csv"
        ancien, sha = gh_lire(fichier)
        tout = pd.concat([ancien, neuf], ignore_index=True) if ancien is not None and len(ancien) else neuf
        return bool(gh_ecrire(fichier, tout.drop_duplicates(["passage", "match", "selection"]), sha))
    except Exception as err:
        print(f"[refus] pas noté : {err}", flush=True)
        return False


def a_maintenir(cand: pd.DataFrame, edge_min) -> dict:
    """{(match, sélection): cote} des paris encore « assez bons » pour rester s'ils sont déjà dans ta bankroll.
    Évite qu'un pick disparaisse et revienne à chaque mise à jour des cotes (avantage qui oscille autour de 3 %)."""
    if cand is None or cand.empty or "Edge" not in cand:
        return {}
    # 20 déc. : les paris ne sont plus retirés ; on garde la cote actuelle de TOUS les paris analysés,
    # pour noter la cote de fermeture (CLV) de chaque pick déjà pris
    return {(str(m), str(s)): c for m, s, c in zip(cand["Match"], cand["Sélection"], cand["Cote"])}


def remplacer_picks(bk: pd.DataFrame, nouveaux: list[dict], encore_modifiable,
                    fichier: str | None = None, maintien: dict | None = None) -> tuple[pd.DataFrame, bool]:
    """Règle simple :
    - Un pick vert garde la cote du moment où il est sorti (c'est là que tu mises).
    - Nouvelle analyse avant le match, pick encore bon : on note juste la nouvelle cote (pour le CLV).
    - Nouvelle analyse avant le match, pick plus bon : on l'enlève de la bankroll.
    - Une fois le match commencé, plus rien ne bouge."""
    import parallele
    if parallele.lecture_seule():
        return bk, False                 # visiteur : la bankroll ne bouge pas
    if parallele.cotes_vieilles():
        return bk, False                 # cotes trop vieilles : on n'ajoute, ne retire et ne change rien
    bk = bk.copy()
    for c_, defaut in (("cote_finale", np.nan), ("note", ""), ("cote_matin", np.nan)):
        if c_ not in bk:
            bk[c_] = defaut
    bk["note"] = bk["note"].fillna("").astype(str)
    apres = pd.DataFrame(nouveaux)
    if len(apres):                              # jamais de nouveau pick sur un match déjà commencé
        apres = apres[apres.apply(encore_modifiable, axis=1)]
    nouv = {(str(r["match"]), str(r["selection"])): r for _, r in apres.iterrows()} if len(apres) else {}
    change = False
    a_enlever = []
    if len(bk):
        modifiables = (bk["statut"] == "En attente") & bk.apply(encore_modifiable, axis=1)
        if "modele" in bk:
            modifiables &= bk["modele"].astype(str) == MODELE   # les paris de l'ancien départ ne sont plus touchés
        for i in bk.index[modifiables]:
            k = (str(bk.at[i, "match"]), str(bk.at[i, "selection"]))
            if k in nouv:
                if "modele" not in bk:
                    bk["modele"] = None
                if str(bk.at[i, "modele"]) != MODELE:
                    continue                       # ancien modèle : reste dans les archives, le nouveau ajoute le sien
                c_new = float(nouv[k]["cote"])
                if pd.isna(bk.at[i, "cote_finale"]) or float(bk.at[i, "cote_finale"]) != c_new or bk.at[i, "note"]:
                    bk.at[i, "cote_finale"], bk.at[i, "note"] = c_new, ""
                    change = True
            elif maintien and k in maintien:
                # encore presque aussi bon : on le garde (pas de va-et-vient), on note juste la cote
                c_new = float(maintien[k])
                if pd.isna(bk.at[i, "cote_finale"]) or float(bk.at[i, "cote_finale"]) != c_new:
                    bk.at[i, "cote_finale"] = c_new
                    change = True
            else:
                # 20 déc. (demande de Jérémy) : un pari pris est GARDÉ à sa cote d'ouverture, même si la cote
                # bouge avant le match. On ne fait que noter la cote de fermeture (pour le CLV) plus haut.
                pass
    if a_enlever:
        # gardé dans l'historique, mais compté nulle part (ni gagné, ni perdu, ni misé)
        bk.loc[a_enlever, "statut"] = "Retiré"
        bk.loc[a_enlever, "gain"] = 0.0
        bk.loc[a_enlever, "note"] = f"retiré par le bot avant le match ({_maintenant()})"
        change = True
    actifs = bk[~bk["statut"].astype(str).str.startswith(("Retiré", "Suivi"))] if len(bk) else bk
    if len(actifs) and "modele" in actifs:
        actifs = actifs[actifs["modele"].astype(str) == MODELE]
    deja = set(zip(actifs["match"].astype(str), actifs["selection"].astype(str))) if len(actifs) else set()
    ajouts = []
    for k, r in nouv.items():
        if k not in deja:
            d = dict(r)
            d["cote_matin"] = d["cote_finale"] = d["cote"]
            d["note"] = ""
            d["ajoute_le"] = _maintenant()             # traçabilité : quand le bot a sorti ce pick
            d["modele"] = MODELE                       # pour juger le nouveau modèle à part
            ajouts.append(d)
    if PAUSE_MISES:
        ajouts = []                                    # barrière 2 : ni ajout, ni notification
    if mode_cotes() == "A":                            # mode strict : prix bet365 réel, daté et frais, sinon rien
        ajouts = [d for d in ajouts if prix_verifiable(d)]
    if ajouts:
        ajouts, hors = limiter_mises(bk, ajouts, fichier)
        # au-dessus du plafond : noté et réglé comme un suivi, jamais compté dans la bankroll
        suivis_ = {(str(d), str(m), str(x)) for d, m, x, t, o in zip(bk["date"], bk["match"], bk["selection"], bk["statut"], bk["note"])
                   if str(t).startswith("Suivi") and o == NOTE_PLAFOND} if len(bk) else set()
        hors = [{**d, "statut": "Suivi", "gain": 0.0, "note": NOTE_PLAFOND} for d in hors
                if (str(d.get("date")), str(d["match"]), str(d["selection"])) not in suivis_]
        if hors:
            bk = pd.concat([bk, pd.DataFrame(hors)], ignore_index=True)
            change = True
    if ajouts:
        bk = pd.concat([bk, pd.DataFrame(ajouts)], ignore_index=True)
        change = True
        notifier(ajouts, fichier)
    return bk, change


NTFY_SUJET_DEFAUT = "jeremy-bot-f83b45cf6a2f"   # le « canal » à suivre dans l'app ntfy
_SPORT_DE = {"bankroll_lnh.csv": "🏒 LNH", "bankroll_nba.csv": "🏀 NBA", "bankroll_nfl.csv": "🏈 NFL",
             "bankroll_ufc.csv": "🥊 UFC"}


def lignes_notif(ajouts: list[dict], dec) -> list[str]:
    """22 déc. (demande de Jérémy) : les paris d'un même match sont regroupés, un match après l'autre (dans
    l'ordre où ils arrivent, donc le meilleur pari d'abord), avec le match en titre."""
    par_match: dict[str, list[dict]] = {}
    for d in ajouts:
        par_match.setdefault(str(d.get("match", "")), []).append(d)
    lignes = []
    for m, ds in par_match.items():
        if lignes:
            lignes.append("")
        lignes.append(f"▶ {m}")
        for d in ds:
            lignes.append(f"• {texte_pari(d.get('marche', ''), d.get('selection', ''))} · cote {dec(d['cote']):.2f} sur bet365 · "
                          f"{float(d.get('mise') or 0):.0f} $")
    return lignes


def notifier(ajouts: list[dict], fichier: str | None) -> None:
    """20 déc. : alerte sur le cellulaire de Jérémy (app gratuite « ntfy ») dès que le robot prend un pari,
    pour qu'il le place sur bet365 avant que la cote bouge. Ne bloque jamais l'app si ça échoue."""
    try:
        import requests
        try:
            sujet = st.secrets.get("NTFY_SUJET") or NTFY_SUJET_DEFAUT
        except Exception:
            sujet = NTFY_SUJET_DEFAUT
        dec = lambda c: (1 + 100 / -float(c)) if float(c) < 0 else (1 + float(c) / 100)
        lignes = lignes_notif(ajouts, dec)
        titre = f"{_SPORT_DE.get(fichier or '', 'Bot')} : {len(ajouts)} nouveau{'x' if len(ajouts) > 1 else ''} pari{'s' if len(ajouts) > 1 else ''}"
        r = requests.post(f"https://ntfy.sh/{sujet}", data="\n".join(lignes).encode("utf-8"), timeout=5,
                          params={"title": titre, "tags": "moneybag", "priority": "high"})
        print(f"[notif] {titre} -> réponse {r.status_code} {r.text[:120] if r.status_code != 200 else ''}", flush=True)
    except Exception as err:
        print(f"[notif] échec : {err}", flush=True)


CHANGE_IDEE = "Le bot a changé d'idée avant le match"


def _dec(c) -> float:
    c = float(c)
    return 1 + 100 / -c if c < 0 else 1 + c / 100


def clv(df: pd.DataFrame) -> tuple[float | None, int, int]:
    """(CLV moyen, nb de picks au CLV positif, nb de picks mesurés).
    22 déc. : CLV = ce que vaut la cote prise selon les chances du MARCHÉ juste avant le match
    (p_fermeture, sans la marge des sites) : p_fermeture × cote décimale − 1. Positif = le bot a pris un
    meilleur prix que le prix juste à la fermeture. Avant (sans p_fermeture) : cote au choix / cote finale."""
    if df is None or not len(df):
        return None, 0, 0
    if "p_fermeture" in df and pd.to_numeric(df["p_fermeture"], errors="coerce").notna().any():
        d = df.assign(_pf=pd.to_numeric(df["p_fermeture"], errors="coerce")).dropna(subset=["cote", "_pf"])
        v = [pf * _dec(c) - 1 for c, pf in zip(d["cote"], d["_pf"])]
    elif "cote_finale" in df and df["cote_finale"].notna().any():
        d = df.dropna(subset=["cote", "cote_finale"])
        v = [(_dec(a) / _dec(b) - 1) for a, b in zip(d["cote"], d["cote_finale"])]
    elif "cote_matin" in df:
        d = df.dropna(subset=["cote_matin", "cote"])
        v = [(_dec(a) / _dec(b) - 1) for a, b in zip(d["cote_matin"], d["cote"])]
    else:
        return None, 0, 0
    if not v:
        return None, 0, 0
    return float(np.mean(v)), int(sum(x > 0 for x in v)), len(v)


def noter_fermeture(bk: pd.DataFrame, cand: pd.DataFrame, encore_modifiable) -> tuple[pd.DataFrame, bool]:
    """22 déc. : à chaque passage AVANT le match, note les chances du marché (p_marche, sans la marge) pour
    chaque pari et suivi encore ouvert. La dernière valeur notée avant le début = la fermeture (pour le CLV).
    Aucune nouvelle requête : ce sont les cotes déjà lues à ce passage. Ne change aucune décision."""
    import parallele
    if parallele.lecture_seule() or bk is None or bk.empty or cand is None or cand.empty:
        return bk, False
    if not {"Match", "Sélection", "p_marche"} <= set(cand.columns):
        return bk, False
    prix = {}
    for m, x, p in zip(cand["Match"].astype(str), cand["Sélection"].astype(str), cand["p_marche"]):
        try:
            p = float(p)
        except (TypeError, ValueError):
            continue
        if p == p and 0 < p < 1:
            prix.setdefault((m, x), p)
    if not prix:
        return bk, False
    bk = bk.copy()
    for c_ in ("p_fermeture", "heure_fermeture"):
        if c_ not in bk:
            bk[c_] = None
    bk["p_fermeture"] = bk["p_fermeture"].astype(object)
    bk["heure_fermeture"] = bk["heure_fermeture"].astype(object)
    change = False
    ouverts = bk["statut"].astype(str).isin(["En attente", "Suivi"])
    if "modele" in bk:
        ouverts &= bk["modele"].astype(str) == MODELE
    for i in bk.index[ouverts]:
        r = bk.loc[i]
        p = prix.get((str(r["match"]), str(r["selection"])))
        if p is None:
            continue
        try:
            if not encore_modifiable(r):
                continue
        except Exception:
            continue
        p = round(p, 4)
        try:
            ancien = float(bk.at[i, "p_fermeture"])
        except (TypeError, ValueError):
            ancien = None
        if ancien is None or ancien != ancien or abs(ancien - p) > 1e-9:
            bk.at[i, "p_fermeture"], bk.at[i, "heure_fermeture"] = p, _maintenant()
            change = True
    return bk, change


def bandeau(txt: str):
    st.markdown(f'<div class="bandeau">{html.escape(txt)}</div>', unsafe_allow_html=True)


def us(c):
    """Cote affichée. 20 déc. : en format DÉCIMAL comme sur bet365 (+174 -> 2,74 ; -120 -> 1,83)."""
    if c is None or pd.isna(c):
        return "—"
    c = float(c)
    if c == 0:
        return "—"
    d = 1 + 100 / -c if c < 0 else 1 + c / 100
    return f"{d:.2f}".replace(".", ",")


_MOTS_LNH = {"points_1plus": ("point", " (but ou passe)"), "points": ("point", " (but ou passe)"),
             "goals": ("but", ""), "assists": ("passe", ""),
             "shots_on_goal": ("tir au but", ""), "goalie_saves": ("arrêt", ""), "total_saves": ("arrêt", "")}


def texte_pari(marche, selection) -> str:
    """22 déc. (demande de Jérémy) : prop LNH en clair, POUR L'AFFICHAGE SEULEMENT (le texte enregistré ne change
    pas, car il sert à reconnaître et à régler les paris). « Bryan Rust plus de 0.5 » -> « 1 point ou plus »."""
    import re
    sel = str(selection)
    mot, precision = _MOTS_LNH.get(str(marche).removeprefix("player_"), (None, ""))
    m = re.fullmatch(r"(.+?) (plus|moins) de (\d+(?:\.\d+)?)(?: (?:buts|passes))?", sel)
    if not mot or not m:
        return sel
    joueur, sens, ligne = m.group(1), m.group(2), float(m.group(3))
    pluriel = lambda n: mot if n < 2 else {"tir au but": "tirs au but"}.get(mot, mot + "s")
    if ligne % 1 != 0.5:                       # ligne ronde : mise remboursée si le joueur fait pile ce chiffre
        return f"{joueur} · {sens} de {ligne:g} {pluriel(ligne)}{precision}"
    if sens == "moins":
        n = int(ligne)
        if n == 0:
            return f"{joueur} · aucun {mot}" + (" (ni but ni passe)" if precision else "") + f" (moins de {ligne:g})"
        return f"{joueur} · {n} {pluriel(n)} ou moins (moins de {ligne:g})"
    n = int(ligne + 0.5)
    rappel = precision if n == 1 else f" (plus de {ligne:g})"
    return f"{joueur} · {n} {pluriel(n)} ou plus{rappel}"


def explication(marche: str, selection: str) -> tuple[str, str]:
    """Titre en mots simples + petite explication du type de pari."""
    m = str(marche)
    if m == "Gagnant":
        return f"{selection} gagne le match", "Pari sur le gagnant (prolongation comprise)"
    if m == "Total":
        try:
            unite = "points" if float(selection.split()[-1]) > 20 else "buts"
        except ValueError:
            unite = ""
        return f"{selection} {unite}".strip(), "Total des deux équipes, prolongation comprise"
    if m in ("Puck line", "Écart"):
        eq, pt = selection.split()[0], selection.split()[-1]
        v = float(pt)
        if v < 0:
            return f"{eq} {pt}", f"{eq} doit gagner par {int(abs(v) + 0.5)} ou plus"
        return f"{eq} {pt}", f"{eq} peut perdre par {int(v - 0.5)} et gagner quand même"
    if m == "Rounds":
        return selection, "Plus de 1.5 = le combat dépasse 2 min 30 du 2e round"
    if m == "Prop":
        if "ne marque pas de touché" in selection:
            return selection, "Sur bet365 : « Marqueur de touché à tout moment » (Anytime TD), côté NON"
        if "touché" in selection:
            return selection, ("Sur bet365 : « Marqueur de touché à tout moment » (Anytime TD). "
                               "Pas le premier touché : n'importe quand dans le match")
        return selection, "Stat du joueur dans le match (prolongation comprise)"
    if m.removeprefix("player_") in _MOTS_LNH:
        sous = {"point": "Un but ou une passe compte pour 1 point (prolongation comprise)",
                "but": "Buts marqués par le joueur, prolongation comprise (pas les tirs de barrage)",
            "passe": "Passes décisives du joueur, prolongation comprise",
            "tir au but": "Tirs cadrés du joueur, prolongation comprise",
                "arrêt": "Arrêts du gardien, prolongation comprise"}[_MOTS_LNH[m.removeprefix("player_")][0]]
        return texte_pari(m, selection), sous
    return selection, m.replace("_", " ")


def carte_pick(r: pd.Series, mon_site: str | None, quand: str, icone: str, attenue: bool = False):
    e = lambda x: html.escape(str(x))
    jouable = r.get("Jouable")
    titre, sous_titre = explication(r["Marché"], r["Sélection"])
    if str(r.get("Sous-titre") or "").strip() and str(r.get("Sous-titre")) != "nan":
        sous_titre = r["Sous-titre"]
    import parallele
    pris = str(r.get("pris_a") or "") not in ("", "nan")
    if pris:
        verdict = f'<span class="verdict info">📌 DÉJÀ PRIS À {e(r["pris_a"]).replace(":", " H ")}</span>'
    elif attenue:
        verdict = '<span class="verdict info">PROCHE, MAIS NON</span>'
    elif parallele.cotes_vieilles():
        verdict = '<span class="verdict info">⏳ COTES À METTRE À JOUR · ATTENDS</span>'
        jouable = None
    elif jouable == "✅":
        verdict = f'<span class="verdict go">✅ JOUE-LE SUR {e(mon_site).upper()}</span>'
    elif jouable == "❌":
        verdict = f'<span class="verdict non">❌ COTE TROP BASSE SUR {e(mon_site).upper()}</span>'
    elif mon_site:   # pas de cote de mon site dans les données : je compare moi-même avec le minimum
        verdict = (f'<span class="verdict go">✅ JOUE-LE SUR {e(mon_site).upper()} '
                   f'SI LA COTE EST {us(r["Cote min."])} OU MIEUX</span>')
    else:
        verdict = '<span class="verdict go">PICK DU BOT</span>'

    btn_site = ""
    if mon_site:
        cls = "ok" if jouable == "✅" else "ko" if jouable == "❌" else ""
        btn_site = (f'<div class="btn {cls}"><div class="lbl">{e(mon_site)}</div>'
                    f'<div class="val">{us(r.get("Cote mon site"))}</div></div>')
    alerte = f'<div class="alerte">⚠️ {e(r["Note"])}</div>' if str(r.get("Note") or "").strip() else ""
    u = unites_de(r)
    if "mise_bk" in r and pd.notna(r["mise_bk"]):
        u = float(r["mise_bk"]) / VALEUR_UNITE        # la mise enregistrée dans ta bankroll (limites comprises)
    if attenue:
        ligne_mise = ""
    elif u <= 0:
        ligne_mise = ('<div class="pied"><span>Mise conseillée</span>'
                      '<span><b>0</b> · plafond atteint : suivi seulement</span></div>')
    else:
        ligne_mise = (f'<div class="pied"><span>LBL_MISE</span>'
                      f'<span><b>{fmt_u(u)}</b> ({u * VALEUR_UNITE:.0f} $)</span></div>')
    import fiches                      # 23 déc. : logos et rôle du joueur (affichage seulement)
    if pris:
        btn_site = ""
    lbl_cote = "Cote prise" if pris else f"Meilleure · {e(r['Book'])}"
    lbl_mise = "Mise du bot" if pris else "Mise conseillée"
    import formes                      # 24 déc. : ses 10 et 20 derniers matchs (affichage seulement)
    sp_ = fiches.sport_de(icone, r)
    forme_ = formes.html_(sp_, r)
    if forme_:                         # sinon la carte dirait deux fois la même chose
        sous_titre = re.sub(r" · \d+/\d+ matchs au-dessus$", "", str(sous_titre))
    ligne_mise = ligne_mise.replace("LBL_MISE", lbl_mise)
    st.markdown(f"""<div class="carte{' attenue' if attenue else ''}">
<div class="bande"><span>{icone} <b>{fiches.match_html(sp_, r["Match"])}</b></span><span>{e(quand)}</span></div>
<div class="corps">
{verdict}
<div class="pari">{fiches.logo_pari(sp_, r)}{e(titre)}</div>
<div class="explic">{e(sous_titre)}</div>{forme_}{fiches.role_html(sp_, r)}
<div class="cotes">
  {btn_site}
  <div class="btn"><div class="lbl">Minimum à accepter</div><div class="val">{us(r["Cote min."])}</div></div>
  <div class="btn"><div class="lbl">{lbl_cote}</div><div class="val">{us(r["Cote"])}</div></div>
</div>
<div class="pied"><span>Chances : {"Pinnacle" if r.get("juge") == "pinnacle" else "bot"} {float(r["p_bot"]):.0%} · marché {float(r["p_marche"]):.0%}</span>
<span>Avantage <b>{float(r["Edge"]):+.1%}</b></span></div>
{ligne_mise}
{alerte}
</div></div>""", unsafe_allow_html=True)


def cartes(df: pd.DataFrame, mon_site, col_quand: str, icone: str, attenue: bool = False):
    for _, r in df.iterrows():
        carte_pick(r, mon_site, str(r.get(col_quand, "")), icone, attenue)


def cartes_par_type(df: pd.DataFrame, mon_site, col_quand: str, icone: str):
    """Top picks en deux parties : les matchs, puis les props des joueurs. Chaque partie est en ordre
    d'heure de match (le premier match de la journée en haut)."""
    if len(df):
        cle_tri = "debut_tri" if "debut_tri" in df else col_quand
        if cle_tri in df:
            df = df.assign(_t=df[cle_tri].astype(str)).sort_values("_t", kind="stable").drop(columns="_t")
    if "type" not in df:
        return cartes(df, mon_site, col_quand, icone)
    equipes_ = df[df["type"] != "prop"]
    props_ = df[df["type"] == "prop"]
    if len(equipes_):
        st.markdown(f"**{icone} Matchs ({len(equipes_)})**")
        cartes(equipes_, mon_site, col_quand, icone)
    if len(props_):
        st.markdown(f"**👤 Props des joueurs ({len(props_)})**")
        cartes(props_, mon_site, col_quand, icone)


def vide(titre: str, txt: str = ""):
    if PAUSE_MISES and titre.startswith("Le marché est juste"):
        titre, txt = "Nouveaux paris en pause", "Aucun pari n'est pris. Les plus proches, pour information seulement :"
    place = st.empty()
    place.markdown(f'<div class="vide"><b>{html.escape(titre)}</b>{html.escape(txt)}</div>', unsafe_allow_html=True)
    if titre.startswith("Le marché est juste"):
        _VIDES[_session()] = place         # corrigé plus bas s'il y a déjà des paris en cours


def aucun_autre_pari() -> None:
    """27 déc. : « Aucun pari ne passe les règles » sous des paris déjà pris portait à confusion. Texte seulement."""
    place = _VIDES.pop(_session(), None)
    if place is not None:
        place.markdown('<div class="vide"><b>Aucun autre pari pour l\'instant</b>Tes paris en cours sont plus haut. '
                       'Les plus proches des règles :</div>', unsafe_allow_html=True)


def stats(items: list[tuple[str, str, str | None]]):
    blocs = "".join(f'<div class="stat"><div class="lbl">{html.escape(l)}</div>'
                    f'<div class="val" style="color:{c or "#F2F2F2"}">{html.escape(v)}</div></div>'
                    for l, v, c in items)
    st.markdown(f'<div class="stats">{blocs}</div>', unsafe_allow_html=True)


def carte_resultat(r: pd.Series, icone: str):
    """Carte d'un pari fictif déjà réglé (ou en attente)."""
    e = lambda x: html.escape(str(x))
    statut = str(r.get("statut", ""))
    gain = float(r.get("gain", 0) or 0)
    if statut == "Gagné":
        verdict = f'<span class="verdict go">✅ GAGNÉ · {gain:+.2f} $</span>'
    elif statut == "Perdu":
        verdict = f'<span class="verdict non">❌ PERDU · {gain:+.2f} $</span>'
    elif statut in ("Remboursé", "Annulé"):
        verdict = f'<span class="verdict info">↩ {e(statut.upper())} · 0 $</span>'
    elif statut.startswith("Suivi"):
        res = statut.split("·")[-1].strip() if "·" in statut else "en attente"
        genre = {NOTE_PLAFOND: "📏 AU-DESSUS DU PLAFOND", NOTE_AURAIT: "🔒 COTE ESTIMÉE",
                 NOTE_NOUVELLE: "🔀 NOUVELLE ÉQUIPE", NOTE_ANCIENNE: "🕰️ ANCIENNE MÉTHODE", NOTE_INCERTAIN: "🚑 JOUEUR INCERTAIN",
                 NOTE_MATCH: "🏟️ PARI DE MATCH"}.get(
            str(r.get("note") or ""), "👀 AVANTAGE TROP PETIT")
        verdict = f'<span class="verdict info">{genre} · {e(res.upper())}</span>'
    elif statut == "Retiré":
        verdict = '<span class="verdict info">🚫 RETIRÉ · pas compté</span>'
    else:
        verdict = '<span class="verdict info">⏳ EN ATTENTE</span>'
    titre, sous_titre = explication(str(r.get("marche", "")), str(r.get("selection", "")))
    # Sur quoi tu as misé, en clair (19 déc.)
    tp = type_pari(r.get("marche", ""))
    sel_ = str(r.get("selection", "")).lower()
    sens = " · OVER (plus de)" if "plus de" in sel_ else " · UNDER (moins de)" if "moins de" in sel_ else ""
    libelle = {"Gagnant": "💰 Gagnant du match (moneyline)", "Total": "🔢 Total du match" + sens,
               "Écart / puck line": "📏 Écart (spread / puck line)", "Props": "👤 Prop de joueur" + sens,
               "Rounds (UFC)": "⏱️ Rounds (UFC)" + sens}.get(tp, tp)
    ligne_clv = ""
    try:
        pf_ = float(r.get("p_fermeture"))
    except (TypeError, ValueError):
        pf_ = None
    if pf_ is not None and pf_ == pf_ and r.get("cote") is not None and pd.notna(r.get("cote")):
        v = pf_ * _dec(r.get("cote")) - 1
        coul_ = "#2ECC8F" if v > 0 else "#FF6B6E" if v < 0 else "#9AA0A6"
        ligne_clv = (f'<div class="explic">Chances du marché juste avant le match : {pf_:.0%} · '
                     f'<b style="color:{coul_}">CLV {v:+.1%}</b></div>')
    cf = r.get("cote_finale") if not ligne_clv else None
    choix, finale = (r.get("cote"), cf) if cf is not None and pd.notna(cf) else (r.get("cote_matin"), r.get("cote"))
    if not ligne_clv and choix is not None and finale is not None and pd.notna(choix) and pd.notna(finale):
        v = _dec(choix) / _dec(finale) - 1
        coul_ = "#2ECC8F" if v > 0 else "#FF6B6E" if v < 0 else "#9AA0A6"
        ligne_clv = (f'<div class="explic">Cote au choix {us(choix)} → finale {us(finale)} · '
                     f'<b style="color:{coul_}">CLV {v:+.1%}</b></div>')
    note_ = str(r.get("note") or "")
    if note_ == NOTE_PLAFOND:
        note_ = "bon pari, pas misé par le bot"
    if note_ and note_ != "nan":
        ligne_clv += f'<div class="explic">🔄 {e(note_)}</div>'
    import fiches                      # 23 déc. : logos et rôle du joueur (affichage seulement)
    sp_ = fiches.sport_de(icone, r)
    role = fiches.role_html(sp_, r) if statut in ("En attente", "Suivi") else ""     # le rôle d'aujourd'hui, pas d'un vieux pari
    st.markdown(f"""<div class="carte">
<div class="bande"><span>{icone} <b>{fiches.match_html(sp_, r.get("match", ""))}</b></span><span>{e(r.get("date", ""))}</span></div>
<div class="corps">{verdict}
<div class="explic"><b>{e(libelle)}</b></div>
<div class="pari">{fiches.logo_pari(sp_, r)}{e(titre)}</div>{role}
<div class="explic">{e(sous_titre)} · cote {us(r.get("cote"))} · mise {float(r.get("mise", 0) or 0) / VALEUR_UNITE:g} u ({float(r.get("mise", 0) or 0):.0f} $)</div>
{ligne_clv}
</div></div>""", unsafe_allow_html=True)


def page_resultats(bk: pd.DataFrame, icone: str, sauvegarde: bool, depart: float = 1000.0):
    """Onglet Résultats : les picks d'hier avec gagné/perdu, puis les 7 derniers jours."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    if not sauvegarde:
        vide("Résultats pas encore sauvegardés",
             "Ajoute GITHUB_TOKEN et GITHUB_REPO dans les Secrets de Streamlit pour garder tes picks d'un jour à l'autre.")
    if bk is None or bk.empty:
        vide("Aucun pick enregistré pour l'instant", "Les Top picks de chaque jour arrivent ici le lendemain.")
        return
    auj = datetime.now(ZoneInfo("America/Toronto")).date()
    hier = (auj - timedelta(days=1)).isoformat()
    bk = bk.copy()
    bk["date"] = bk["date"].astype(str)
    h = bk[bk["date"] == hier]
    reg = h[h["statut"].isin(["Gagné", "Perdu"])]
    g = h.loc[h["statut"].isin(["Gagné", "Perdu"]), "gain"].astype(float).sum() if len(h) else 0.0
    couleur = VERT_TXT if g > 0 else ROUGE_TXT if g < 0 else None
    # ---- Bilan : taux de réussite par jour, de la semaine et depuis le début
    fini = bk[bk["statut"].isin(["Gagné", "Perdu"])].copy()
    df_attente = bk[bk["statut"] == "En attente"]

    def resume(df):
        n = len(df)
        gagnes = int((df["statut"] == "Gagné").sum())
        mise = df["mise"].astype(float).sum() if n else 0.0
        profit = df["gain"].astype(float).sum() if n else 0.0
        return n, gagnes, (gagnes / n if n else None), profit, (profit / mise if mise else None)

    mise_de = lambda df: df["mise"].astype(float).sum() if len(df) else 0.0
    debut_semaine = (auj - timedelta(days=auj.weekday())).isoformat()   # depuis lundi
    _, _, taux_sem, profit_sem, roi_sem = resume(fini[fini["date"] >= debut_semaine])
    n_tot, g_tot, taux_tot, profit_tot, roi_tot = resume(fini)
    pct = lambda x: "—" if x is None else f"{x:.0%}"
    coul = lambda x: VERT_TXT if (x or 0) > 0 else ROUGE_TXT if (x or 0) < 0 else None
    st.markdown("**Bilan**")
    stats([("Réussite semaine", pct(taux_sem), None),
           ("Profit semaine", f"{profit_sem / VALEUR_UNITE:+.1f} u · {profit_sem:+.0f} $", coul(profit_sem)),
           ("ROI semaine", "—" if roi_sem is None else f"{roi_sem:+.1%}", coul(roi_sem))])
    stats([("Réussite totale", f"{pct(taux_tot)} ({g_tot}/{n_tot})", None),
           ("Profit total", f"{profit_tot / VALEUR_UNITE:+.1f} u · {profit_tot:+.0f} $", coul(profit_tot)),
           ("ROI total", "—" if roi_tot is None else f"{roi_tot:+.1%}", coul(roi_tot))])
    m_sem, m_tot = mise_de(fini[fini["date"] >= debut_semaine]), mise_de(fini)
    stats([("Misé semaine", f"{m_sem / VALEUR_UNITE:g} u · {m_sem:.0f} $", None),
           ("Misé total", f"{m_tot / VALEUR_UNITE:g} u · {m_tot:.0f} $", None),
           ("En jeu", f"{mise_de(df_attente) / VALEUR_UNITE:g} u · {mise_de(df_attente):.0f} $", None)])
    c_moy, c_bat, c_n = clv(bk[bk["statut"].isin(["Gagné", "Perdu", "Remboursé"])])
    if c_n:
        stats([("CLV moyen", f"{c_moy:+.1%}", VERT_TXT if c_moy > 0 else ROUGE_TXT if c_moy < 0 else None),
               ("Cote finale battue", f"{c_bat}/{c_n}", None),
               ("Taux", f"{c_bat / c_n:.0%}", None)])
    st.caption("ROI = profit ÷ total misé. Exemple : 45 $ de profit sur 300 $ misés = +15 %. "
               "CLV = la cote quand le bot a choisi le pick, comparée à la cote juste avant le match. "
               "Un CLV positif la plupart du temps = le bot trouve de la vraie valeur, même avant 200 paris.")
    if not fini.empty:
        par_jour = (fini.groupby("date")
                        .apply(lambda d: pd.Series({"Picks": len(d),
                                                    "Fiche": f"{(d['statut'] == 'Gagné').sum()}-{(d['statut'] == 'Perdu').sum()}",
                                                    "Réussite": f"{(d['statut'] == 'Gagné').mean():.0%}",
                                                    "Profit": f"{d['gain'].astype(float).sum():+.2f} $"}),
                               include_groups=False)
                        .sort_index(ascending=False).reset_index().rename(columns={"date": "Jour"}))
        with st.expander("Réussite jour par jour"):
            st.dataframe(par_jour, hide_index=True, width="stretch")
        if n_tot < 100:
            st.caption(f"Seulement {n_tot} picks réglés : il en faut au moins 100 à 200 avant de conclure "
                       "que le bot est vraiment rentable.")

    st.markdown("**Hier**")
    stats([("Fiche", f"{(reg['statut'] == 'Gagné').sum()}-{(reg['statut'] == 'Perdu').sum()}", None),
           ("Gain", f"{g:+.2f} $", couleur),
           ("Solde", f"{depart + bk.loc[bk['statut'].isin(['Gagné', 'Perdu']), 'gain'].astype(float).sum():,.0f} $", None)])
    if h.empty:
        vide("Aucun pick hier")
    else:
        for _, r in h.iterrows():
            carte_resultat(r, icone)
    avant = bk[(bk["date"] < hier) & (bk["date"] >= (auj - timedelta(days=8)).isoformat())]
    if not avant.empty:
        with st.expander(f"Jours précédents ({len(avant)} picks)"):
            for _, r in avant.sort_values("date", ascending=False).iterrows():
                carte_resultat(r, icone)


# ---------------------------------------------------------------------------------------------------------------
# 22 déc. : combien de lignes le bot regarde à chaque passage (demande de Jérémy). Seul le robot écrit.
FICHIER_ANALYSES = "stats_analyse.csv"
COLONNES_ANALYSES = ["heure", "jour", "sport", "lignes", "props", "matchs", "vraie_cote", "passent"]


def compter_analyse(sport: str, cand: pd.DataFrame, top: pd.DataFrame, maintenant: datetime) -> dict:
    """Une ligne de résumé : lignes regardées, dont props / paris de match, avec une vraie cote bet365, et
    combien passent toutes les règles (= paris pris)."""
    c = cand if cand is not None else pd.DataFrame()
    n = len(c)
    props = int((c["type"].astype(str) == "prop").sum()) if n and "type" in c else 0
    vraie = int((~c["Book"].astype(str).str.contains("cote typique", regex=False)).sum()) if n and "Book" in c else 0
    return {"heure": maintenant.strftime("%Y-%m-%d %H:%M"), "jour": maintenant.date().isoformat(), "sport": sport,
            "lignes": n, "props": props, "matchs": n - props, "vraie_cote": vraie,
            "passent": int(len(top)) if top is not None else 0}


def noter_analyse(sport: str, cand: pd.DataFrame, top: pd.DataFrame, gh_lire, gh_ecrire,
                  maintenant: datetime | None = None, garder_jours: int = 60) -> bool:
    """Ajoute le résumé de ce passage dans stats_analyse.csv (robot seulement). Ne fait jamais planter l'app."""
    try:
        import parallele
        if parallele.lecture_seule():
            return False
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        maintenant = maintenant or datetime.now(ZoneInfo("America/Toronto")).replace(tzinfo=None)
        noter_refus(sport, gh_lire, gh_ecrire, maintenant)
        df, sha = gh_lire(FICHIER_ANALYSES)
        if df is None or df.empty or not set(COLONNES_ANALYSES) <= set(df.columns):
            df = pd.DataFrame(columns=COLONNES_ANALYSES)
        df = pd.concat([df, pd.DataFrame([compter_analyse(sport, cand, top, maintenant)])], ignore_index=True)
        limite = (maintenant.date() - timedelta(days=garder_jours)).isoformat()
        df = df[df["jour"].astype(str) >= limite]
        return bool(gh_ecrire(FICHIER_ANALYSES, df[COLONNES_ANALYSES], sha))
    except Exception as err:
        print(f"[analyses] pas noté : {err}", flush=True)
        return False


HEURES_PASSAGE = (8, 11, 14, 17, 20, 23, 2)     # mêmes heures fixes que robot.py (HEURES_FIXES)


def cle_passage(heure: str) -> str:
    """22 déc. : à chaque heure fixe, le robot est réveillé 2 ou 3 fois (GitHub et cron-job.org) et refait
    l'analyse. Ces réveils (minutes 0 à 24) sont UN seul passage. Les passages d'avant-match restent séparés."""
    try:
        h, m = int(str(heure)[11:13]), int(str(heure)[14:16])
    except ValueError:
        return str(heure)
    return f"{str(heure)[:13]}h" if h in HEURES_PASSAGE and m < 25 else str(heure)


def resume_analyses(df: pd.DataFrame, jour: str) -> pd.DataFrame:
    """Tableau du jour pour le Bilan : par sport, nombre de passages, lignes regardées au dernier passage et au
    maximum, et paris qui passent les règles au dernier passage."""
    if df is None or df.empty or not set(COLONNES_ANALYSES) <= set(df.columns):
        return pd.DataFrame()
    d = df[df["jour"].astype(str) == jour].copy()
    if d.empty:
        return pd.DataFrame()
    for c_ in ("lignes", "props", "matchs", "vraie_cote", "passent"):
        d[c_] = pd.to_numeric(d[c_], errors="coerce").fillna(0).astype(int)
    out = []
    for sp, g in d.sort_values("heure").groupby("sport", sort=False):
        der = g.iloc[-1]
        out.append({"Sport": sp, "Passages": g["heure"].map(cle_passage).nunique(), "Dernier": str(der["heure"])[-5:],
                    "Lignes regardées": int(der["lignes"]), "dont props": int(der["props"]),
                    "dont matchs": int(der["matchs"]), "Vraie cote bet365": int(der["vraie_cote"]),
                    "Passent les règles": int(der["passent"]), "Max de la journée": int(g["lignes"].max())})
    return pd.DataFrame(out)


def afficher_analyses(gh_lire, jour: str) -> None:
    """Section du Bilan : ce que le bot a regardé aujourd'hui."""
    try:
        df, _ = gh_lire(FICHIER_ANALYSES)
    except Exception:
        return
    t = resume_analyses(df, jour)
    st.subheader("🔎 Ce que le bot a regardé aujourd'hui")
    if t.empty:
        st.caption("Pas encore de passage du robot noté aujourd'hui.")
        return
    st.dataframe(t, hide_index=True, use_container_width=True)
    st.caption("Chiffres du dernier passage de chaque sport, pour les matchs pas encore commencés. "
               "« Lignes regardées » = chaque pari possible (un joueur + une stat + une ligne, ou un gagnant / "
               "total / écart de match). « Passent les règles » = paris que le bot prend.")
