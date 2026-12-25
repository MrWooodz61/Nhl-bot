"""Onglet « 🎯 Bonnes chances » (NBA, NFL et LNH), 24 déc., demande de Jérémy. Deux listes, chacune avec son bilan :
  🎯 Bonnes chances : 70 % et plus de passer, ET bet365 paie au moins le juste prix (cote de 1,20 ou plus).
  💰 Meilleur prix  : bet365 paie au moins le juste prix de Pinnacle, à la même ligne. Passe environ une fois sur deux.
Rien n'est misé : ces picks vivent dans leur propre fichier (bonnes_chances_nba.csv, _nfl.csv, _lnh.csv), jamais dans la bankroll.
Études du 24 déc. (saison 2026-27, une prop par joueur) : voir juge.py. À 70 % et plus et au juste prix : NBA 75 % passés, NFL 81 %
(48 paris seulement), LNH aucun pari de la saison (bet365 paie toujours ces props moins que leur juste prix).
Aucune requête de plus : on utilise les lectures bet365 et Pinnacle que le robot fait déjà (voir juge.py)."""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import juge

FICHIER = "bonnes_chances_nba.csv"
FICHIERS = {"NBA": FICHIER, "NFL": "bonnes_chances_nfl.csv", "LNH": "bonnes_chances_lnh.csv"}
ICONES = {"NBA": "🏀", "NFL": "🏈", "LNH": "🏒"}
NOTES = {"NBA": "Ils sortent vers 14 h les jours de match (environ 1 h 15 avant le premier match, s'il commence à 15 h ou avant).",
         "NFL": "Ils sortent le jour du match : vers 12 h pour les matchs de 13 h, vers 14 h pour ceux de l'après-midi et du soir.",
         "LNH": "Ils sortent vers 14 h les jours de match (environ 1 h 15 avant le premier match, s'il commence à 15 h ou avant)."}
CHANCES_MIN = 0.70          # choisi avec Jérémy le 24 déc. : ne pas baisser
COTE_MIN = 1.20
AVANTAGE_MAX = 0.12         # au-dessus : presque toujours une erreur de prix
MISE = 10.0
LISTES = {"chances": ("🎯 Bonnes chances", "70 % et plus de passer, et bet365 paie au moins le juste prix."),
          "prix": ("💰 Meilleur prix", "bet365 paie plus que Pinnacle, le site le plus précis. Passe environ une fois sur deux, mais "
                   "mieux payé que le risque.")}


# ce que la liste « Meilleur prix » a donné sur la saison, par sport
PRECISIONS = {"NFL": "bet365 paie plus que Pinnacle, le site le plus précis. Dans le test de la saison, 58 % ont passé.",
              "LNH": "bet365 paie plus que Pinnacle, le site le plus précis. Au hockey ce n'est pas encore prouvé : 40 % ont passé dans le "
                     "test de la saison, avec des cotes autour de 3,00. Le bot mise seulement sur ceux de 3 % d'avantage et plus, avec les plafonds."}


def _dec_us(dec: float) -> int | None:
    import oddspapi
    return oddspapi._us(dec)


def candidats(b365, pin, a_venir: pd.DataFrame, connus: dict, absents: set, nbp, maintenant, sport: str = "NBA") -> list[dict]:
    """Les picks des deux listes, matchs pas encore commencés. connus = {nom normalisé: nom ESPN}."""
    import oddspapi
    if a_venir is None or a_venir.empty or not juge.lues_ensemble(b365, pin, maintenant):
        return []
    canon = juge.nom_commun(connus, nbp.norm)
    ch = juge.chances(pin, a_venir, canon, sport)
    ech = juge.echelle(ch)
    out = []
    for _, m in a_venir.iterrows():
        if not juge.a_temps(m["debut"], maintenant, sport):
            continue
        match, mieux = f"{m['vis']} @ {m['dom']}", {}
        for (marche, k, ligne, plus), dec in juge.prix(b365, m, canon, sport).items():
            if k not in connus or k in absents:
                continue
            exact = ch.get((match, marche, k, ligne))
            if exact is not None:
                p, source = exact, "même ligne"
            elif (match, marche, k) in ech:
                p, source = juge.selon_echelle(marche, ligne, ech[(match, marche, k)]), "calculée"
            else:
                continue
            if p is None:
                continue
            p = p if plus else 1 - p
            av = p * dec - 1
            if not -1e-9 <= av <= AVANTAGE_MAX or _dec_us(dec) is None:
                continue
            for liste in (["prix"] if exact is not None else []) + (["chances"] if p >= CHANCES_MIN and dec >= COTE_MIN else []):
                if (liste, k) not in mieux or av > mieux[(liste, k)]["edge_pin"]:
                    mieux[(liste, k)] = {
                        "liste": liste, "date": m["debut"].date().isoformat(), "date_espn": m["date_espn"], "debut": m["debut"].isoformat(),
                        "match": match, "marche": marche if sport == "LNH" else "Prop",
                        "selection": juge.selection_lnh(connus[k], marche, plus, ligne) if sport == "LNH"
                        else nbp.texte(connus[k], marche, plus, ligne, nbp.MARCHES[marche][1]),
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


def matchs_lnh(reps, jour: str, tz) -> pd.DataFrame:
    """Les matchs LNH du jour, dans le format que candidats() attend."""
    from datetime import datetime
    out = []
    for m in reps:
        try:
            debut = datetime.fromisoformat(f"{jour}T{str(m.start_local)[:5]}:00").replace(tzinfo=tz)
        except ValueError:
            continue
        out.append({"vis": m.away.abbrev, "dom": m.home.abbrev, "nom_vis": m.away.name, "nom_dom": m.home.name, "debut": debut, "date_espn": jour})
    return pd.DataFrame(out)


AMBIGUS_LNH = {"eliaspettersson"}      # deux joueurs du même nom chez les Canucks


def noms_lnh(pin, norm) -> dict:
    """{clé: nom lisible} des joueurs que Pinnacle offre."""
    noms = {juge.lisible(l["joueur"]) for ev in pin or [] for l in ev.get("lignes", []) if l.get("prop") and l.get("joueur")}
    return {norm(n): n for n in noms if norm(n) not in AMBIGUS_LNH and not norm(n).startswith("eliasnils")}


def _joueur_lnh(box, nom: str):
    """La ligne du joueur dans la feuille de match : même nom de famille et même initiale, un seul possible. Sinon None."""
    from oddspapi import _nom_normal
    cible = _nom_normal(nom)
    trouves = []
    for cote in ("homeTeam", "awayTeam"):
        for groupe in ("forwards", "defense", "goalies"):
            for pl in ((box or {}).get("playerByGameStats") or {}).get(cote, {}).get(groupe, []):
                x = _nom_normal(pl.get("name", {}).get("default", ""))
                if x and cible and x[-1] == cible[-1] and x[0][:1] == cible[0][:1]:
                    trouves.append(pl)
    return trouves[0] if len(trouves) == 1 else None


def regler_lnh(df: pd.DataFrame, jeux_du, feuille) -> tuple[pd.DataFrame, bool]:
    """jeux_du(jour) -> {match: numéro} des matchs finis ; feuille(numéro) -> feuille de match de la LNH."""
    import ui
    if df.empty:
        return df, False
    df, change, boites = df.copy(), False, {}
    df["gain"] = df["gain"].astype(float)
    for jour in sorted(set(df.loc[df["statut"] == "En attente", "date"].astype(str))):
        jeux = jeux_du(jour)
        for i, r in df[(df["date"].astype(str) == jour) & (df["statut"] == "En attente")].iterrows():
            g = jeux.get(r["match"])
            if g is None:
                continue
            if g not in boites:
                boites[g] = feuille(g)
            if not (boites[g] or {}).get("playerByGameStats"):
                continue
            pl = _joueur_lnh(boites[g], str(r["joueur"]))
            if pl is None or str(pl.get("toi", "")).strip() in ("", "00:00", "0:00"):
                df.at[i, "statut"], df.at[i, "gain"], change = "Remboursé", 0.0, True
                continue
            buts, passes = int(pl.get("goals") or 0), int(pl.get("assists") or 0)
            val = {"points": buts + passes, "goals": buts, "assists": passes, "shots_on_goal": int(pl.get("sog", pl.get("shots", 0)) or 0)}[r["stat"]]
            diff = (val - float(r["point"])) * (-1 if " moins de " in str(r["selection"]) else 1)
            df.at[i, "statut"] = "Gagné" if diff > 0 else "Perdu" if diff < 0 else "Remboursé"
            df.at[i, "gain"] = round(float(r["mise"]) * (ui._dec(r["cote"]) - 1), 2) if diff > 0 else -float(r["mise"]) if diff < 0 else 0.0
            change = True
    return df, change


def _fr(x: float, n: int = 2) -> str:
    return f"{x:.{n}f}".replace(".", ",")


def _texte(sport: str, r) -> str:
    if sport != "LNH":
        return str(r["selection"])
    import ui
    return ui.texte_pari(str(r["stat"]), str(r["selection"]))


def carte(r: pd.Series, sport: str = "NBA") -> None:
    import fiches
    import formes
    import ui
    e = lambda x: html.escape(str(x))
    p, dec, s = float(r["chances"]), ui._dec(r["cote"]), str(r["statut"])
    couleur, txt = {"Gagné": ("go", "✅ PASSÉ"), "Perdu": ("non", "❌ PERDU"), "Remboursé": ("info", "↩ REMBOURSÉ"), "Annulé": ("info", "↩ REMBOURSÉ")}.get(
        s, ("info", "⏳ À VENIR"))
    heure = str(r.get("debut") or "")[11:16].replace(":", " h ")
    st.markdown(f"""<div class="carte">
<div class="bande"><span>{ICONES[sport]} <b>{fiches.match_html(sport, r["match"])}</b></span><span>{e(heure or r["date"])}</span></div>
<div class="corps"><span class="verdict {couleur}">{txt}</span>
<div class="pari">{fiches.logo_pari(sport, r)}{e(_texte(sport, r))}</div>
{formes.html_(sport, r) + fiches.role_html(sport, r) if s == "En attente" else ""}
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


def page(df: pd.DataFrame, aujourdhui: str, sport: str = "NBA") -> None:
    import ui
    ui.bandeau(f"Deux listes de props {sport}. Rien n'est misé ici et ta bankroll ne bouge pas. Aucun pari n'est sûr : même à 75 %, un "
               "sur quatre perd. Attention aux combinés.")
    jour = df[df["date"].astype(str) == aujourdhui] if len(df) else df
    if jour.empty:
        ui.vide("Aucun pick pour l'instant", NOTES[sport])
    else:
        for k, (titre, explication) in LISTES.items():
            explication = PRECISIONS.get(sport, explication) if k == "prix" else explication
            d = jour[jour["liste"] == k].sort_values("chances" if k == "chances" else "edge_pin", ascending=False)
            st.markdown(f"### {titre} ({len(d)})")
            vide = "Aucun aujourd'hui." + (" C'est normal au hockey : bet365 paie presque toujours ces props moins que leur juste prix."
                                          if sport == "LNH" and k == "chances" else "")
            st.caption(explication if len(d) else vide)
            for _, r in d.head(8).iterrows():
                carte(r, sport)
            if len(d) > 8:
                with st.expander(f"Voir les {len(d) - 8} autres"):
                    for _, r in d.iloc[8:].iterrows():
                        carte(r, sport)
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
                carte(r, sport)
