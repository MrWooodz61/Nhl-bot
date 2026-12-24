"""Onglet « 🎯 Bonnes chances » (NBA), 24 déc., demande de Jérémy. Deux listes, chacune avec son bilan :
  🎯 Bonnes chances : 70 % et plus de passer, ET bet365 paie au moins le juste prix (cote de 1,20 ou plus).
  💰 Meilleur prix  : bet365 paie au moins le juste prix de Pinnacle, à la même ligne. Passe environ une fois sur deux.
Rien n'est misé : ces picks vivent dans leur propre fichier (bonnes_chances_nba.csv), jamais dans la bankroll.
Étude « max » (449 matchs, 14 h, points / rebonds / passes / tirs de 3, une prop par joueur) : voir RESULTATS.
Aucune requête de plus : on utilise les lectures bet365 et Pinnacle que le robot fait déjà (voir juge.py)."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import juge

FICHIER = "bonnes_chances_nba.csv"
CHANCES_MIN = 0.70          # choisi avec Jérémy le 24 déc. : ne pas baisser
COTE_MIN = 1.20
AVANTAGE_MAX = 0.12         # au-dessus : presque toujours une erreur de prix
MISE = 10.0
LISTES = {"chances": ("🎯 Bonnes chances", "70 % et plus de passer, et bet365 paie au moins le juste prix."),
          "prix": ("💰 Meilleur prix", "bet365 paie plus que Pinnacle, le site le plus précis. Passe environ une fois sur deux, mais "
                   "mieux payé que le risque.")}


def _dec_us(dec: float) -> int | None:
    import oddspapi
    return oddspapi._us(dec)


def candidats(b365, pin, a_venir: pd.DataFrame, connus: dict, absents: set, nbp, maintenant) -> list[dict]:
    """Les picks des deux listes, matchs pas encore commencés. connus = {nom normalisé: nom ESPN}."""
    import oddspapi
    if a_venir is None or a_venir.empty or not juge.lues_ensemble(b365, pin, maintenant):
        return []
    canon = juge.nom_commun(connus, nbp.norm)
    ch = juge.chances(pin, a_venir, canon)
    ech = juge.echelle(ch)
    out = []
    for _, m in a_venir.iterrows():
        if not juge.a_temps(m["debut"], maintenant):
            continue
        match, mieux = f"{m['vis']} @ {m['dom']}", {}
        for (marche, k, ligne, plus), dec in juge.prix(b365, m, canon).items():
            if k not in connus or k in absents:
                continue
            exact = ch.get((match, marche, k, ligne))
            if exact is not None:
                p, source = exact, "même ligne"
            elif (match, marche, k) in ech:
                p, source = juge.plus_de(ligne, ech[(match, marche, k)][0], juge.DISPERSION[marche]), "calculée"
            else:
                continue
            p = p if plus else 1 - p
            av = p * dec - 1
            if not -1e-9 <= av <= AVANTAGE_MAX or _dec_us(dec) is None:
                continue
            for liste in (["prix"] if exact is not None else []) + (["chances"] if p >= CHANCES_MIN and dec >= COTE_MIN else []):
                if (liste, k) not in mieux or av > mieux[(liste, k)]["edge_pin"]:
                    mieux[(liste, k)] = {
                        "liste": liste, "date": m["debut"].date().isoformat(), "date_espn": m["date_espn"], "debut": m["debut"].isoformat(),
                        "match": match, "marche": "Prop", "selection": nbp.texte(connus[k], marche, plus, ligne, nbp.MARCHES[marche][1]),
                        "point": ligne, "cote": _dec_us(dec), "mise": MISE, "statut": "En attente", "gain": 0.0, "joueur": connus[k],
                        "stat": marche, "chances": round(p, 4), "edge_pin": round(av, 4), "source": source, "lu_bet365": oddspapi.lu_le(b365)}
        out += mieux.values()
    return sorted(out, key=lambda r: (r["liste"], -r["edge_pin"]))


def ajouter(df: pd.DataFrame, neufs: list[dict]) -> tuple[pd.DataFrame, bool]:
    """Un pick reste comme il est sorti la première fois : jamais retiré, jamais remplacé."""
    cle = lambda r: tuple(str(r[c]) for c in ("liste", "date", "match", "joueur"))
    deja = {cle(r) for r in df.to_dict("records")} if len(df) else set()
    aj = [r for r in neufs if cle(r) not in deja]
    return (pd.concat([df, pd.DataFrame(aj)], ignore_index=True) if len(df) else pd.DataFrame(aj), True) if aj else (df, False)


def regler(df: pd.DataFrame, saison: pd.DataFrame, feuille, regler_prop) -> tuple[pd.DataFrame, bool]:
    import memoire
    if df.empty or saison is None or saison.empty:
        return df, False
    df, change = df.copy(), False
    df["gain"] = df["gain"].astype(float)
    finis = {f"{m['vis']} @ {m['dom']}|{memoire.texte_id(m['date_espn'])}": m["id"] for _, m in saison.iterrows()}
    for i, r in df[df["statut"] == "En attente"].iterrows():
        mid = finis.get(f"{r['match']}|{memoire.texte_id(r['date_espn'])}")
        res = regler_prop(r, feuille(mid)) if mid is not None else None
        if res is not None:
            df.at[i, "statut"], df.at[i, "gain"] = res[0], float(res[1])
            change = True
    return df, change


def _fr(x: float, n: int = 2) -> str:
    return f"{x:.{n}f}".replace(".", ",")


def carte(r: pd.Series) -> None:
    import fiches
    import ui
    e = lambda x: html.escape(str(x))
    p, dec, s = float(r["chances"]), ui._dec(r["cote"]), str(r["statut"])
    couleur, txt = {"Gagné": ("go", "✅ PASSÉ"), "Perdu": ("non", "❌ PERDU"), "Remboursé": ("info", "↩ REMBOURSÉ")}.get(
        s, ("info", "⏳ À VENIR"))
    heure = str(r.get("debut") or "")[11:16].replace(":", " h ")
    st.markdown(f"""<div class="carte">
<div class="bande"><span>🏀 <b>{fiches.match_html("NBA", r["match"])}</b></span><span>{e(heure or r["date"])}</span></div>
<div class="corps"><span class="verdict {couleur}">{txt}</span>
<div class="pari">{fiches.logo_pari("NBA", r)}{e(r["selection"])}</div>
{fiches.role_html("NBA", r) if s == "En attente" else ""}
<div class="cotes">
  <div class="btn"><div class="lbl">Chances</div><div class="val">{p:.0%}</div></div>
  <div class="btn"><div class="lbl">bet365</div><div class="val">{_fr(dec)}</div></div>
  <div class="btn"><div class="lbl">Prends-la à</div><div class="val">{_fr(1 / p)} et +</div></div>
</div></div></div>""", unsafe_allow_html=True)


def bilan(df: pd.DataFrame) -> list[dict]:
    """Une ligne par liste : paris réglés, passés, prévu, rendement et argent à 10 $ par pari."""
    f = df[df["statut"].isin(["Gagné", "Perdu"])] if len(df) else df
    out = []
    for k, (nom, _) in LISTES.items():
        x = f[f["liste"] == k] if len(f) else f
        if len(x):
            n, g = int((x["statut"] == "Gagné").sum()), x["gain"].astype(float).sum()
            out.append({"Liste": nom, "Passés": f"{n} sur {len(x)} ({n / len(x):.0%})", "Prévu": f"{x['chances'].astype(float).mean():.0%}",
                        "À 10 $ chacun": f"{g:+.2f} $".replace(".", ","),
                        "Rendement": f"{g / x['mise'].astype(float).sum():+.1%}".replace(".", ",")})
    return out


def page(df: pd.DataFrame, aujourdhui: str) -> None:
    import ui
    ui.bandeau("Deux listes de props NBA. Rien n'est misé ici et ta bankroll ne bouge pas. Aucun pari n'est sûr : même à 75 %, un "
               "sur quatre perd. Attention aux combinés.")
    jour = df[df["date"].astype(str) == aujourdhui] if len(df) else df
    if jour.empty:
        ui.vide("Aucun pick pour l'instant", "Ils sortent vers 14 h les jours de match (vers 11 h 30 pour un match de midi).")
    else:
        for k, (titre, explication) in LISTES.items():
            d = jour[jour["liste"] == k].sort_values("chances" if k == "chances" else "edge_pin", ascending=False)
            st.markdown(f"### {titre} ({len(d)})")
            st.caption(explication if len(d) else "Aucun aujourd'hui.")
            for _, r in d.head(8).iterrows():
                carte(r)
            if len(d) > 8:
                with st.expander(f"Voir les {len(d) - 8} autres"):
                    for _, r in d.iloc[8:].iterrows():
                        carte(r)
    st.markdown("### Bilan")
    lignes = bilan(df)
    if lignes:
        st.dataframe(pd.DataFrame(lignes), hide_index=True, width="stretch")
        st.caption("Prévu = les chances calculées. Il faut au moins 200 paris par liste avant de conclure.")
    else:
        st.caption("Pas encore de pick réglé.")
    avant = df[df["date"].astype(str) < aujourdhui] if len(df) else df
    if len(avant):
        with st.expander(f"Jours précédents ({len(avant)} picks)"):
            for _, r in avant.sort_values(["date", "liste", "chances"], ascending=False).head(40).iterrows():
                carte(r)
