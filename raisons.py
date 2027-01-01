"""Les raisons de chaque pick de basket et la règle des joueurs incertains (1er janv. 2027, demande de Jérémy).

1. Blessures : le rapport OFFICIEL de la NBA (un PDF aux 15 minutes) s'ajoute à ESPN, souvent en retard. Absent = pas de pari. Incertain =
   pas de pari tant que son statut n'est pas clair ; le pari est noté en suivi à part (« incertains »), pour savoir si la règle aide.
   Si le rapport n'est pas lisible, on garde ESPN, comme avant.
2. Raisons : cote juste, moyenne, minutes, match de la veille, coéquipiers absents. Affichées et gardées dans raisons_nba.csv. Elles ne
   changent AUCUN choix : testé le 1er janv. sur 24 688 lignes, aucune ne permet d'enlever des paris avec profit.
Aucune requête de cotes ici. Rien n'écrit dans une bankroll."""
from __future__ import annotations

import io
import re
import unicodedata
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

ET = ZoneInfo("America/Toronto")
PDF = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{:%Y-%m-%d_%I_%M%p}.pdf"
FICHIER = "raisons_nba.csv"
ABSENT, INCERTAIN, JOUE = ("out", "doubtful", "injured reserve"), ("questionable", "day-to-day", "game-time decision"), ("available", "probable")
STATUTS = ("out", "doubtful", "questionable", "probable", "available")
COLS = ["date", "match", "selection", "p_pinnacle", "moyenne", "sous", "sur", "n", "min5", "min_avant", "hier", "absents", "statut", "raison",
        "source", "note_le", "statut_maj", "maj_le"]
MIN_MATCHS, NB5, IMPORTANT_MIN, IMPORTANT_PTS = 10, 5, 26, 15
STAT = {"player_points": ("PTS", "points"), "player_rebounds": ("REB", "rebonds"), "player_assists": ("AST", "passes"), "player_threes": ("3PT", "tirs de 3")}
CORPS = {"ankle": "cheville", "knee": "genou", "back": "dos", "spine": "dos", "thumb": "pouce", "finger": "doigt", "wrist": "poignet", "hand": "main",
         "hamstring": "ischio-jambier", "calf": "mollet", "foot": "pied", "toe": "orteil", "hip": "hanche", "groin": "aine", "shoulder": "épaule",
         "elbow": "coude", "illness": "malade", "rest": "repos", "quadriceps": "cuisse", "thigh": "cuisse", "head": "tête", "concussion": "commotion",
         "rib": "côtes", "achilles": "tendon d'Achille", "personal": "raison personnelle", "nose": "nez", "eye": "œil", "neck": "cou", "leg": "jambe"}


def _ascii(x) -> str:
    return unicodedata.normalize("NFKD", str(x or "")).encode("ascii", "ignore").decode().lower()


def cle(nom) -> str:
    return " ".join(w for w in re.sub(r"[^a-z0-9 ]", "", _ascii(nom).replace("-", " ")).split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def raison_fr(x) -> str:
    return CORPS.get(str(x or "").strip().lower(), "")


# ---------------------------------------------------------------- rapport officiel

def corps_du_jour(texte: str, jour) -> str:
    t = re.sub(r"[^a-z0-9,/]", "", _ascii(texte))
    m = re.split(r"(\d{2}/\d{2}/20\d{2})", t)
    return "".join(b for a, b in zip(m[1::2], m[2::2]) if a == f"{jour:%m/%d/%Y}")


def lire(texte: str, noms, jour) -> dict:
    """Texte du PDF -> {clé du joueur: statut}. « Nom, PrénomStatut », espaces enlevés : ça marche même si le PDF colle les mots."""
    corps, out = corps_du_jour(texte, jour), {}
    for nom in set(noms):
        p = _ascii(nom).split()
        if len(p) < 2:
            continue
        fam = re.sub(r"[^a-z0-9]", "", "".join(w for w in p[1:] if w.strip(".") not in ("jr", "sr", "ii", "iii", "iv")))
        m = re.search(fam + r"(?:jr|sr|ii|iii|iv)?," + re.sub(r"[^a-z0-9]", "", p[0]) + "(" + "|".join(STATUTS) + ")", corps)
        if m:
            out[cle(nom)] = m.group(1)
    return out


def equipes_remises(texte: str, noms_equipes: dict, jour) -> set:
    """Les équipes (abréviations) qui ont déjà remis leur liste aujourd'hui. noms_equipes : {abréviation: nom complet}."""
    corps, out = corps_du_jour(texte, jour), set()
    for ab, nom in noms_equipes.items():
        n = re.sub(r"[^a-z0-9]", "", _ascii(nom))
        if "clippers" in n:
            n = "laclippers" if "laclippers" in corps else "losangelesclippers"
        if n and n in corps and n + "notyetsubmitted" not in corps:
            out.add(ab)
    return out


def telecharger(maintenant: datetime, http=None) -> tuple[str, str]:
    """(texte du rapport le plus récent, son heure « 14:15 »), ou ("", ""). Ne lève jamais d'erreur."""
    try:
        import pypdf
        if http is None:
            import requests
            http = lambda u: requests.get(u, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        t = maintenant.astimezone(ET)
        case = t.replace(minute=t.minute // 15 * 15, second=0, microsecond=0)
        for i in range(6):
            c = case - timedelta(minutes=15 * i)
            r = http(PDF.format(c))
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                return "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(r.content)).pages), f"{c:%H:%M}"
    except Exception as err:
        print(f"[rapport NBA] {type(err).__name__} : {err}", flush=True)
    return "", ""


def statuts(bl: pd.DataFrame, texte: str, heure: str, noms, noms_equipes: dict, equipe_de: dict, jour) -> dict:
    """{clé: {statut: absent | incertain, raison, source}}. Le rapport officiel passe avant ESPN. Un joueur qu'ESPN dit incertain, mais que son
    équipe n'a pas mis sur sa liste déjà remise, joue. « Absent » selon ESPN reste absent (prudence), sauf si le rapport dit le contraire."""
    espn = {}
    for r in (bl.to_dict("records") if bl is not None and len(bl) else []):
        espn[cle(r.get("joueur"))] = (str(r.get("statut") or "").lower(), raison_fr(r.get("blessure")))
    off = lire(texte, set(noms) | {r for r in (bl["joueur"] if bl is not None and len(bl) else [])}, jour) if texte else {}
    remises = equipes_remises(texte, noms_equipes, jour) if texte else set()
    out, noms_de = {}, {cle(n): n for n in list(bl["joueur"] if bl is not None and len(bl) else []) + list(noms)}
    for k in set(espn) | set(off):
        s, raison = espn.get(k, ("", ""))
        src = "ESPN"
        if k in off:
            s, src = off[k], f"NBA, {heure}"
        elif s in INCERTAIN and equipe_de.get(k) in remises:
            continue
        g = "absent" if s in ABSENT else "incertain" if s in INCERTAIN else None
        if g:
            out[k] = {"nom": noms_de.get(k, k), "statut": g, "raison": raison, "source": src}   # rien = il joue, à notre connaissance
    return out


# ---------------------------------------------------------------- feuilles de match

def profils(feuilles: pd.DataFrame, saison: pd.DataFrame) -> dict:
    """{clé: {equipe, MIN: [...], PTS: [...], ..., jours: [...]}} du plus ancien au plus récent."""
    if feuilles is None or feuilles.empty or saison is None or saison.empty:
        return {}
    import memoire
    quand = {memoire.texte_id(i): d for i, d in zip(saison["id"], saison["debut"])}
    f = feuilles.copy()
    f["_t"] = pd.to_datetime(f["match_id"].map(memoire.texte_id).map(quand), utc=True, errors="coerce")
    for c in ("MIN", "PTS", "REB", "AST", "3PT"):
        f[c] = pd.to_numeric(f[c], errors="coerce")
    f = f[f["_t"].notna() & (f["MIN"] > 0)].sort_values("_t")
    f["_j"] = f["_t"].dt.tz_convert(ET).dt.date
    return {k: {"nom": g["joueur"].iloc[-1], "equipe": g["equipe"].iloc[-1], "jours": list(g["_j"]), **{c: list(g[c]) for c in ("MIN", "PTS", "REB", "AST", "3PT")}}
            for k, g in f.assign(_k=f["joueur"].map(cle)).groupby("_k")}


def raisons(joueur: str, stat: str, ligne: float, jour, prof: dict, stat_de: dict) -> dict:
    """Les faits d'un pari (rien d'inventé : une donnée manquante reste vide)."""
    k, out = cle(joueur), {}
    p = prof.get(k)
    col = STAT.get(stat, (None, ""))[0]
    if p and col:
        v, m = [x for x in p[col] if x == x], p["MIN"]
        if len(v) >= MIN_MATCHS:
            out.update(moyenne=round(sum(v) / len(v), 1), sous=sum(x < ligne for x in v), sur=sum(x > ligne for x in v), n=len(v))
        if len(m) >= MIN_MATCHS + NB5:
            out.update(min5=round(sum(m[-NB5:]) / NB5, 1), min_avant=round(sum(m[:-NB5]) / len(m[:-NB5]), 1))
        out["hier"] = int(jour - timedelta(days=1) in p["jours"])
        l = []
        for k2, s in stat_de.items():
            q = prof.get(k2)
            if s["statut"] == "absent" and k2 != k and q and q["equipe"] == p["equipe"]:
                mi, pt = sum(q["MIN"][-10:]) / len(q["MIN"][-10:]), [x for x in q["PTS"][-10:] if x == x]
                pts = sum(pt) / len(pt) if pt else 0
                if mi >= IMPORTANT_MIN or pts >= IMPORTANT_PTS:
                    l.append((-pts, q["nom"]))
        out["absents"] = ", ".join(n for _, n in sorted(l)[:3])
    s = stat_de.get(k)
    if s:
        out.update(statut=s["statut"], raison=s["raison"], source=s["source"])
    return out


def joueur_de(selection) -> str:
    return re.split(r" · | (?:plus|moins) de ", str(selection), maxsplit=1)[0].strip()


def tableau(bk: pd.DataFrame, jour, prof: dict, stat_de: dict, pin: dict, maintenant: datetime) -> pd.DataFrame:
    """Une ligne par pari de joueur d'aujourd'hui pas encore réglé. pin : {(match, clé, stat, ligne): chances du « plus de »}."""
    l = []
    for r in (bk.to_dict("records") if bk is not None and len(bk) else []):
        if str(r.get("date"))[:10] != jour.isoformat() or str(r.get("statut")) not in ("En attente", "Suivi") or str(r.get("marche")) != "Prop":
            continue
        pt, st_, sel = pd.to_numeric(r.get("point"), errors="coerce"), str(r.get("stat") or ""), str(r["selection"])
        if pt != pt or st_ not in STAT:
            continue
        j = joueur_de(sel)
        d = raisons(j, st_, float(pt), jour, prof, stat_de)
        p = pin.get((str(r["match"]), cle(j), st_, float(pt)))
        if p is not None:
            d["p_pinnacle"] = round(p if " plus de " in sel else 1 - p, 4)
        l.append({"date": jour.isoformat(), "match": str(r["match"]), "selection": sel, **d, "note_le": f"{maintenant:%Y-%m-%d %H:%M}"})
    return pd.DataFrame(l, columns=COLS)


def fusionner(ancien: pd.DataFrame, neuf: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """Les raisons du moment du choix ne changent plus jamais. On ajoute les nouveaux paris et on note le DERNIER statut à part (statut_maj)."""
    if neuf is None or neuf.empty:
        return ancien, False
    if ancien is None or ancien.empty:
        return neuf, True
    a = ancien.copy()
    for c in ("statut", "statut_maj", "maj_le"):
        a[c] = (a[c] if c in a else pd.Series("", index=a.index)).astype(object).where(lambda x: x.notna(), "")
    lieu = {k: i for i, k in zip(a.index, zip(a["date"].astype(str), a["match"].astype(str), a["selection"].astype(str)))}
    ajouts, change = [], False
    for r in neuf.to_dict("records"):
        i = lieu.get((r["date"], r["match"], r["selection"]))
        if i is None:
            ajouts.append(r)
            continue
        st_ = (str(r["statut"]) if _ok(r["statut"]) else "joue") + (f" ({r['source']})" if _ok(r["statut"]) and _ok(r["source"]) else "")
        avant = a.at[i, "statut_maj"] or (a.at[i, "statut"] or "joue")
        if st_.split(" (")[0] != str(avant).split(" (")[0]:
            a.at[i, "statut_maj"], a.at[i, "maj_le"], change = st_, r["note_le"], True
    if ajouts:
        a, change = pd.concat([a, pd.DataFrame(ajouts)], ignore_index=True), True
    return (a, True) if change else (ancien, False)


def noter(gh_lire, gh_ecrire, tab: pd.DataFrame) -> None:
    """Le robot seulement. Ne fait jamais planter la page."""
    import parallele
    try:
        if parallele.est_robot() and len(tab):
            a, sha = gh_lire(FICHIER)
            tout, change = fusionner(a, tab)
            if change:
                gh_ecrire(FICHIER, tout, sha)
    except Exception as err:
        print(f"[raisons] {type(err).__name__} : {err}", flush=True)


def index(fichier: pd.DataFrame, tab: pd.DataFrame | None = None) -> dict:
    """{(date, match, sélection): raisons}. Le fichier (moment du choix) passe avant ce qui est recalculé à l'écran."""
    out = {}
    for d in (tab, fichier):
        for r in (d.to_dict("records") if d is not None and len(d) else []):
            out[(str(r["date"])[:10], str(r["match"]), str(r["selection"]))] = r
    return out


# ---------------------------------------------------------------- textes

def _v(x, n=1) -> str:
    return f"{float(x):.{n}f}".replace(".", ",").removesuffix(",0")


def _ok(x) -> bool:
    return x is not None and x == x and str(x) not in ("", "nan", "None")


def phrases(r: dict, p_bot, cote, stat: str = "", selection: str = "", site: str = "bet365") -> list[str]:
    """Les lignes « pourquoi » d'une carte. r : une ligne de raisons_nba.csv (ou {})."""
    out = []
    pp = r.get("p_pinnacle")
    p = float(pp) if _ok(pp) else float(p_bot)
    if p > 0:
        out.append(f"💰 {f'Pinnacle lui donne {100 * p:.0f} %. ' if _ok(pp) else ''}Cote juste {_v(1 / p, 2)}, {site} paye {_v(cote, 2)}")
        if _ok(pp) and p * float(cote) < 1:
            out.append("⚠️ Selon Pinnacle, cette cote est trop basse")
    if _ok(r.get("moyenne")) and _ok(r.get("n")):
        mot = next((m for c, m in STAT.values() if selection.endswith(m)), STAT.get(stat, ("", ""))[1])
        moins = " moins de " in selection
        out.append(f"📊 {_v(r['moyenne'])} {mot} par match, {'sous' if moins else 'au-dessus de'} la ligne dans {int(float(r['sous' if moins else 'sur']))} matchs sur {int(float(r['n']))}")
    if _ok(r.get("min5")) and _ok(r.get("min_avant")):
        out.append(f"⏱️ {_v(r['min5'], 0)} minutes ces 5 derniers matchs, {_v(r['min_avant'], 0)} avant")
    if _ok(r.get("hier")) and int(float(r["hier"])):
        out.append("😴 A joué hier")
    if _ok(r.get("absents")):
        out.append(f"👥 Coéquipiers absents : {r['absents']}")
    if _ok(r.get("statut_maj")):
        t, h = str(r["statut_maj"]), str(r.get("maj_le") or "")[11:16]
        out.append(f"✅ Confirmé, il joue (à {h})" if t.startswith("joue") else f"🚑 {t[:1].upper() + t[1:]}, appris à {h}")
    elif _ok(r.get("statut")):
        out.append(f"🚑 {str(r['statut']).capitalize()}" + (f" : {r['raison']}" if _ok(r.get("raison")) else "") + (f" ({r['source']})" if _ok(r.get("source")) else ""))
    return out
