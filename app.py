"""
Bot LNH — paris du jour (Streamlit)

Secrets (Streamlit Cloud > Settings > Secrets) :
    PROPLINE_API_KEY = "ta_cle_propline"
    # Facultatif, pour garder le journal dans ton dépôt GitHub :
    GITHUB_TOKEN = "github_pat_..."
    GITHUB_REPO  = "ton_nom/nhl-bot"
"""
from __future__ import annotations

import base64
import io
import time
from datetime import date, datetime, timedelta
from math import erf, exp, log, sqrt
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import streamlit as st



def _recharger_modules_modifies() -> None:
    """Quand tu téléverses de nouveaux fichiers, Streamlit relance app.py mais garde les ANCIENS
    parallele.py, ui.py, etc. en mémoire (erreur du 18 déc. : « no attribute 'en_arriere_plan' »).
    Ici, on recharge tout fichier de l'app qui a changé depuis son dernier chargement."""
    import importlib
    import os
    import sys
    base = None
    for nom in ("parallele", "memoire", "fiches", "formes", "ui", "distributions", "saison_joueurs", "moneypuck", "oddspapi", "dfo", "an_lnh",
                "compare_props", "nhl_props", "nba_props", "nfl_props", "juge", "bonnes", "raisons", "simple", "equipes", "ufc"):
        mod = sys.modules.get(nom)
        if mod is None or not getattr(mod, "__file__", None):
            continue
        try:
            mt = os.path.getmtime(mod.__file__)
        except OSError:
            continue
        # Pas encore marqué = chargé par une ANCIENNE version de l'app : on le recharge une fois pour être sûr
        # (erreur du 18 déc. : « no attribute 'lecture_seule' » malgré le nouveau fichier).
        # 27 déc. : les fonctions de cotes (equipes, nba_props, nfl_props, ufc) sont enveloppées par parallele.py à leur chargement.
        # Quand parallele.py change, il faut donc les recharger aussi, sinon elles gardent l'ancienne enveloppe.
        if nom == "parallele":
            base = mt
        if getattr(mod, "_charge_a", None) != mt or getattr(mod, "_charge_avec", None) != base:
            mod = importlib.reload(mod)
            mod._charge_a, mod._charge_avec = mt, base
            print(f"[modules] {nom} rechargé (nouveau fichier)", flush=True)


_recharger_modules_modifies()
import parallele as _p0  # noqa: E402
_p0.nouvelle_page()

import nhl_props as nhl  # noqa: E402
import parallele as parallele_  # noqa: E402

TZ = ZoneInfo("America/Toronto")
NHL = "https://api-web.nhle.com/v1"
PROPLINE = "https://api.prop-line.com/v1/sports/hockey_nhl"

# Réglages trouvés avec tes tests dans Colab
LAM = 30               # lissage des forces d'équipe
K_GARDIEN = 3.0        # poids du gardien
FATIGUE_B2B = 0.15     # 2e match en 2 soirs : environ 0,15 but de moins au différentiel (≈ 3 % de buts pour/contre)
TIRS_PAR_MATCH = 28
PRIOR_TIRS = 1000
MIN_MATCHS_TEST = 150

# Règles prudentes de Gab pour les Top picks
COTE_MIN_US, COTE_MAX_US = -200, 250
EDGE_MIN_EQUIPE, EDGE_MIN_PROP, EDGE_SUSPECT = 0.03, 0.03, 0.12
NB_PICKS = 50   # 20 déc. : tous les picks qui passent les filtres (plus de top 5)
MISE = 10.0
BANKROLL_DEPART = 1000.0
PRIOR_MATCHS = 20
PRIOR_PROP = 40   # recalibré 19 déc. : le marché pèse plus (edges de 10 % partout = modèle trop confiant)
SITES_PREFERES = ("bet365", "mise", "loto", "betway", "stake")   # proposés d'office comme « Mon site »
SITES_MANUELS = ["bet365", "bet99", "betway", "thescore", "miseojeu"]   # toujours dans le menu, même sans cotes


def choisir_mon_site(livres, cle_widget):
    """Menu « Mon site » : le site où tu paries. La meilleure cote reste celle de tout le marché."""
    livres = sorted({str(b) for b in livres if b} | set(SITES_MANUELS))
    defaut = next((b for p in SITES_PREFERES for b in livres if p in b.lower()), None)
    options = ["(aucun)"] + livres
    choix = st.selectbox("Mon site (où je parie)", options,
                         index=options.index(defaut) if defaut else 0, key=cle_widget)
    return None if choix == "(aucun)" else choix


def jouable(cote_site, cote_min):
    """✅ si la cote de mon site est égale ou meilleure que la cote minimale."""
    if cote_site is None or pd.isna(cote_site) or cote_min is None:
        return "—"
    return "✅" if cote_en_decimal(float(cote_site)) >= cote_en_decimal(float(cote_min)) - 1e-9 else "❌"


def meilleure_ligne(df, sites=None):
    """Ligne avec la meilleure cote de tout le marché."""
    return None if df.empty else df.loc[df["cote"].apply(cote_en_decimal).idxmax()]

st.set_page_config(page_title="Bot de paris", page_icon="🏒", layout="centered")


def secret(nom: str) -> str | None:
    try:
        return st.secrets[nom]
    except Exception:
        return None


# ---------------------------------------------------------------- utilitaires

def get_json(url: str, params: dict | None = None, essais: int = 6):
    import parallele
    propline = "prop-line" in url
    if propline and parallele.lecture_seule():
        return None                    # visiteur : n'utilise jamais ton forfait PropLine
    if propline and parallele.quota_epuise():
        return None                    # forfait PropLine du jour épuisé : inutile d'attendre
    for i in range(min(essais, 4)):
        try:
            t0 = time.time()
            r = requests.get(url, params=params, timeout=30)
            if propline:
                parallele.noter_restantes(r.headers)
                try:
                    print(f"[propline] {r.status_code} {time.time() - t0:.1f}s "
                          f"{len(getattr(r, 'content', b'') or b'') // 1024} Ko "
                          f"{url.split('/sports/')[-1][:60]} reste={parallele.restantes()}", flush=True)
                except Exception:
                    pass
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:   # trop de requêtes : on patiente un peu (jamais plus de 5 s)
                attente = r.headers.get("Retry-After")
                try:
                    corps = r.json() if propline else {}
                except ValueError:
                    corps = {}
                if isinstance(corps, dict):
                    attente = corps.get("retry_after_seconds", attente)
                try:
                    attente = float(attente)
                except (TypeError, ValueError):
                    attente = 2.0 * (i + 1)
                if propline and (attente > 60 or "daily" in str(corps).lower() or "upgrade" in str(corps).lower()):
                    parallele.marquer_epuise()   # limite du jour atteinte
                    return None
                time.sleep(min(attente, 5.0))
                continue
            return None
        except requests.RequestException:
            time.sleep(2)
    return None


def proba(marge: float, sigma: float) -> float:
    return 0.5 * (1 + erf(marge / (sigma * sqrt(2))))


def logit(p: float) -> float:
    return log(p / (1 - p))


def melanger(p_marche: float, p_modele: float, w: float) -> float:
    # Le modèle maison ne peut pas s'éloigner de plus de 20 points du marché (19 déc.) :
    # sinon une seule erreur (mauvaise ligne, stat bizarre) donne un faux avantage de 10 %.
    p_modele = min(p_marche + 0.2, 0.98, max(p_marche - 0.2, 0.02, p_modele))
    return 1 / (1 + exp(-((1 - w) * logit(p_marche) + w * logit(p_modele))))


def cote_en_proba(c: float) -> float:
    return -c / (-c + 100) if c < 0 else 100 / (c + 100)


def cote_en_decimal(c: float) -> float:
    return 1 + 100 / -c if c < 0 else 1 + c / 100


def log_loss(p, y) -> float:
    p = np.clip(np.asarray(p, float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def debut_saison(jour: date) -> date:
    return date(jour.year if jour.month >= 8 else jour.year - 1, 10, 1)


# ---------------------------------------------------------------- données (en cache)

def en_parallele(fn, elements, travailleurs: int = 4) -> list:
    """Exécute fn sur chaque élément avec plusieurs requêtes à la fois (beaucoup plus rapide)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=travailleurs) as ex:
        return list(ex.map(fn, elements))


MAX_FEUILLES = 40   # feuilles de match lues par chargement (le reste vient aux visites suivantes)


@st.cache_data(ttl=6 * 3600, show_spinner="Chargement de la saison (rapide après la 1re fois)…")
def charger_saison(jusqua: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Résultats de saison régulière + gardien partant de chaque match.

    Tout est gardé dans GitHub (cache_saison_lnh.csv, cache_departs_lnh.csv) : on ne redemande
    à la LNH que les journées et les feuilles de match qui manquent.
    """
    fin = date.fromisoformat(jusqua)
    debut = debut_saison(fin).isoformat()
    sai, sha_s = gh_lire("cache_saison_lnh.csv")
    dep, sha_d = gh_lire("cache_departs_lnh.csv")
    colonnes_s = ["date", "id", "dom", "vis", "marge", "bd", "bv"]
    colonnes_d = ["date", "equipe", "gardien", "nom", "tirs", "buts", "id"]
    sai = sai[sai["date"].astype(str) >= debut] if not sai.empty and set(colonnes_s) <= set(sai.columns) \
        else pd.DataFrame(columns=colonnes_s)
    dep = dep if not dep.empty and set(colonnes_d) <= set(dep.columns) else pd.DataFrame(columns=colonnes_d)

    # 1) journées manquantes (on refait toujours les 2 dernières, au cas où un match finissait tard)
    connus = set(sai["date"].astype(str))
    jours, j = [], date.fromisoformat(debut)
    while j < fin:
        d = j.isoformat()
        if d not in connus or j >= fin - timedelta(days=2):
            jours.append(d)
        j += timedelta(days=1)
    scores = en_parallele(lambda d: (d, get_json(f"{NHL}/score/{d}")), jours)
    nouveaux = []
    for d, sc in scores:
        if sc is None:          # erreur : on réessaiera la prochaine fois
            continue
        for g in sc.get("games", []):
            if g.get("gameType") != 2 or g.get("gameState") not in ("FINAL", "OFF"):
                continue
            h, a = g["homeTeam"], g["awayTeam"]
            nouveaux.append({"date": d, "id": int(g["id"]), "dom": h["abbrev"], "vis": a["abbrev"],
                             "marge": h["score"] - a["score"], "bd": h["score"], "bv": a["score"]})
    change_s = bool(nouveaux)
    if nouveaux:
        sai = pd.concat([sai, pd.DataFrame(nouveaux)], ignore_index=True)
        sai["id"] = sai["id"].astype(int)
        sai = sai.drop_duplicates("id", keep="last").sort_values("date").reset_index(drop=True)

    # 2) feuilles de match manquantes (gardien partant), les plus récentes d'abord, MAX_FEUILLES par fois
    lus = set(pd.to_numeric(dep["id"], errors="coerce").dropna().astype(int))
    a_lire = [(r.date, int(r.id)) for r in sai.itertuples() if int(r.id) not in lus][::-1][:MAX_FEUILLES]
    boxes = en_parallele(lambda t: (t[0], t[1], get_json(f"{NHL}/gamecenter/{t[1]}/boxscore")), a_lire)
    lignes = []
    for d, gid, bx in boxes:
        if not bx:
            continue
        for cote in ("homeTeam", "awayTeam"):
            for gb in bx.get("playerByGameStats", {}).get(cote, {}).get("goalies", []):
                if gb.get("starter"):
                    lignes.append({"date": d, "equipe": bx[cote]["abbrev"], "gardien": gb["playerId"],
                                   "nom": gb["name"]["default"], "tirs": gb.get("shotsAgainst") or 0,
                                   "buts": gb.get("goalsAgainst") or 0, "id": gid})
    change_d = bool(lignes)
    if lignes:
        dep = pd.concat([dep, pd.DataFrame(lignes)], ignore_index=True)
    if not dep.empty:
        dep = dep.drop_duplicates(["equipe", "date"], keep="last").sort_values("date").reset_index(drop=True)
        dep = dep[dep["date"].astype(str) >= debut]

    if change_s:
        gh_ecrire("cache_saison_lnh.csv", sai, sha_s)
    if change_d:
        gh_ecrire("cache_departs_lnh.csv", dep, sha_d)
    sai = sai.astype({"marge": int, "bd": int, "bv": int})
    dep = dep.astype({"gardien": int, "tirs": float, "buts": float})
    return sai.drop(columns=["id"]), dep.drop(columns=["id"])


def effet_gardien(tirs, buts, moy):
    sv = (tirs - buts + PRIOR_TIRS * moy) / (tirs + PRIOR_TIRS)
    return (sv - moy) * TIRS_PAR_MATCH


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def construire_modele(saison: pd.DataFrame, departs: pd.DataFrame):
    """Forces d'équipe (sans l'effet gardien) + effet actuel de chaque gardien."""
    dep = departs.copy()
    if dep.empty:
        dep = pd.DataFrame([{"date": "", "equipe": "", "gardien": 0, "nom": "", "tirs": 0, "buts": 0}])
    dep["tirs"], dep["buts"] = dep["tirs"].astype(float), dep["buts"].astype(float)
    dep["gardien"] = dep["gardien"].astype(int)
    dep["tirs_avant"] = dep.groupby("gardien")["tirs"].cumsum() - dep["tirs"]
    dep["buts_avant"] = dep.groupby("gardien")["buts"].cumsum() - dep["buts"]
    cum = dep.groupby("date")[["tirs", "buts"]].sum().cumsum().shift(1)
    moy_jour = (1 - cum["buts"] / cum["tirs"]).fillna(0.900)
    dep["effet"] = [effet_gardien(t, b, moy_jour[d]) for t, b, d in zip(dep["tirs_avant"], dep["buts_avant"], dep["date"])]
    eff = dep.set_index(["date", "equipe"])["effet"]

    s = saison.copy()
    g_dom = np.array([eff.get((d, e), 0.0) for d, e in zip(s["date"], s["dom"])])
    g_vis = np.array([eff.get((d, e), 0.0) for d, e in zip(s["date"], s["vis"])])
    marge = s["marge"].values - K_GARDIEN * (g_dom - g_vis)

    equipes = sorted(set(s["dom"]) | set(s["vis"]))
    idx = {e: i for i, e in enumerate(equipes)}
    X = np.zeros((len(s), len(equipes) + 1))
    for k, (d, v) in enumerate(zip(s["dom"], s["vis"])):
        X[k, idx[d]], X[k, idx[v]], X[k, -1] = 1, -1, 1
    P = np.eye(X.shape[1]) * LAM
    P[-1, -1] = 0
    b = np.linalg.solve(X.T @ X + P, X.T @ marge)
    sigma = float(np.std(marge - X @ b)) or 2.3
    forces = dict(zip(equipes, b[:-1]))

    moy = 1 - dep["buts"].sum() / dep["tirs"].sum() if dep["tirs"].sum() > 0 else 0.900
    tot = dep.groupby("gardien")[["tirs", "buts"]].sum()
    effets = {int(g): effet_gardien(r.tirs, r.buts, moy) for g, r in tot.iterrows()}
    noms = dict(zip(dep["gardien"].astype(int), dep["nom"]))
    return forces, float(b[-1]), sigma, effets, noms


@st.cache_data(ttl=20 * 60, show_spinner="Gardiens probables et blessés…")
def rapports_du_jour(jour: str, avec_props: bool, cle: str | None):
    marches = nhl.DEFAULT_MARKETS if avec_props else []
    # Si le site de la LNH refuse des demandes, certaines équipes reviennent SANS gardien.
    # On réessaie (les réponses déjà reçues restent en mémoire, donc seules les manquantes sont redemandées).
    props_de, restantes_0 = {}, None
    for essai in range(3):
        # Les props (PropLine) ne sont demandées qu'au 1er essai : les essais suivants sont pour les gardiens
        # seulement, sinon chaque essai redemandait toutes les props (requêtes gaspillées).
        avec = avec_props and essai == 0
        reps, restantes = nhl.build_reports(date.fromisoformat(jour), marches if avec else [],
                                            cle if avec else None, nhl.PROPLINE_BASE)
        if essai == 0:
            props_de = {m.game_id: m.props for m in reps}
            restantes_0 = restantes
        else:
            for m in reps:
                m.props = props_de.get(m.game_id, m.props)
            restantes = restantes or restantes_0
        manquants = [t.abbrev for m in reps for t in (m.away, m.home) if not t.probable_goalie]
        if not manquants:
            break
        print(f"[gardiens] essai {essai + 1} : pas de gardien pour {manquants}", flush=True)
        time.sleep(3)
    if reps and len(manquants) > len(reps):   # plus de la moitié des équipes sans gardien : on ne garde pas ça
        raise RuntimeError("gardiens LNH non disponibles pour l'instant")
    if not reps:
        # L'horaire est vide : vrai jour sans match, ou l'API LNH a refusé (trop de demandes) ?
        sc = get_json(f"{NHL}/score/{jour}") or {}
        if any(g.get("gameType") in (2, 3) for g in sc.get("games", [])) or not sc:
            # Il y a des matchs (ou on ne sait pas) : on ne garde PAS ce résultat vide en mémoire
            raise RuntimeError("horaire LNH non disponible pour l'instant")
    return reps, restantes


@parallele_.en_arriere_plan(ttl=15 * 60, texte="Cotes des books…")
def cotes_du_jour(cle: str, matchs: tuple[tuple[str, str, str, str], ...]) -> pd.DataFrame:
    """matchs = (abbr_vis, abbr_dom, nom_vis, nom_dom). Cotes h2h de chaque book."""
    evts = get_json(f"{PROPLINE}/events", {"apiKey": cle}) or []
    import parallele
    getj = parallele.avance(get_json, [
        (f"{PROPLINE}/events/{e['id']}/odds", {"apiKey": cle, "markets": "h2h"})
        for e in [e for vis_, dom_, nv_, nd_ in matchs for e in evts if isinstance(e, dict)
                   and nhl.norm(e.get("home_team", "")) == nhl.norm(nd_) and nhl.norm(e.get("away_team", "")) == nhl.norm(nv_)]])
    lignes = []
    for vis, dom, nom_vis, nom_dom in matchs:
        ev = next((e for e in evts if nhl.norm(e.get("home_team", "")) == nhl.norm(nom_dom)
                   and nhl.norm(e.get("away_team", "")) == nhl.norm(nom_vis)), None)
        if not ev:
            continue
        data = getj(f"{PROPLINE}/events/{ev['id']}/odds", {"apiKey": cle, "markets": "h2h"}) or {}
        for bk in data.get("bookmakers", []):
            for mk in bk.get("markets", []):
                if mk.get("key") != "h2h":
                    continue
                for o in mk.get("outcomes", []):
                    if o.get("price") is None:
                        continue
                    eq = dom if nhl.norm(o["name"]) == nhl.norm(nom_dom) else vis if nhl.norm(o["name"]) == nhl.norm(nom_vis) else None
                    if eq:
                        lignes.append({"match": f"{vis} @ {dom}", "equipe": eq, "book": bk.get("key"), "cote": o["price"]})
    return pd.DataFrame(lignes)


# ---------------------------------------------------------------- journal (GitHub)

# Les données (résultats, mémoire) vont dans une branche à part, « donnees ».
# Si on les écrivait dans « main » (là où est le code), Streamlit croirait que le code a changé
# et redémarrerait l'app à chaque sauvegarde (vu dans le log du 18 déc. : « Updated app! »).
BRANCHE = "donnees"


def _gh():
    tok, repo = secret("GITHUB_TOKEN"), secret("GITHUB_REPO")
    if not tok or not repo:
        return None, None
    return {"Authorization": f"Bearer {str(tok).strip()}"}, str(repo).strip()


@st.cache_resource(show_spinner=False)
def _memo_branche() -> dict:
    return {"ok": False}


def _branche_prete() -> bool:
    """Crée la branche « donnees » si elle n'existe pas encore (vérifié une seule fois quand ça marche)."""
    memo = _memo_branche()
    if memo["ok"]:
        return True
    memo["ok"] = _verifier_branche()
    return memo["ok"]


def _verifier_branche() -> bool:
    h, repo = _gh()
    if not h:
        return False
    b = requests.get(f"https://api.github.com/repos/{repo}/branches/{BRANCHE}", headers=h, timeout=20)
    if b.status_code == 200:
        return True
    info = requests.get(f"https://api.github.com/repos/{repo}", headers=h, timeout=20)
    defaut = info.json().get("default_branch", "main") if info.status_code == 200 else "main"
    ref = requests.get(f"https://api.github.com/repos/{repo}/git/ref/heads/{defaut}", headers=h, timeout=20)
    if ref.status_code != 200:
        return False
    c = requests.post(f"https://api.github.com/repos/{repo}/git/refs", headers=h, timeout=20,
                      json={"ref": f"refs/heads/{BRANCHE}", "sha": ref.json()["object"]["sha"]})
    if c.status_code not in (200, 201, 422):   # 422 = existe déjà
        print(f"[github] création de la branche refusée : {c.status_code} {c.text[:200]}", flush=True)
        return False
    return True


@st.cache_resource(show_spinner=False)
def _lectures_ratees() -> dict:
    return {}


def _csv_de(j: dict, h: dict, repo: str) -> pd.DataFrame:
    contenu = j.get("content") or ""
    if not contenu.strip() and j.get("size", 0):
        # fichier de plus de 1 Mo : GitHub ne le met pas dans la réponse, on le lit autrement
        b = requests.get(f"https://api.github.com/repos/{repo}/git/blobs/{j['sha']}", headers=h, timeout=60)
        b.raise_for_status()
        contenu = b.json().get("content") or ""
    texte = base64.b64decode(contenu).decode()
    return pd.read_csv(io.StringIO(texte)) if texte.strip() else pd.DataFrame()


_BASES: dict = {}      # sha lu -> tableau lu (les 40 derniers), pour fusionner si un autre passage écrit entre-temps


def _retenir_base(fichier: str, sha: str, df: pd.DataFrame) -> None:
    if fichier.startswith("bankroll"):
        _BASES[(fichier, sha)] = df.copy()
        for k in list(_BASES)[:-40]:
            _BASES.pop(k, None)


def gh_lire(fichier: str) -> tuple[pd.DataFrame, str | None]:
    """Lit un fichier. Si la lecture rate (réseau, GitHub en panne…), le fichier est bloqué en
    écriture : on n'écrase JAMAIS ton historique avec une copie vide ou incomplète."""
    h, repo = _gh()
    if not h:
        return pd.DataFrame(), None
    ratees = _lectures_ratees()
    url = f"https://api.github.com/repos/{repo}/contents/{fichier}"
    try:
        if _branche_prete():
            r = requests.get(url, headers=h, params={"ref": BRANCHE}, timeout=30)
            if r.status_code == 200:
                j = r.json()
                df = _csv_de(j, h, repo)
                ratees.pop(fichier, None)
                _retenir_base(fichier, j["sha"], df)
                return df, j["sha"]
            if r.status_code != 404:
                raise RuntimeError(f"lecture {r.status_code}")
        # pas encore dans « donnees » : on reprend l'ancienne copie de « main » (une seule fois)
        r = requests.get(url, headers=h, timeout=30)
        if r.status_code == 404:
            ratees.pop(fichier, None)
            return pd.DataFrame(), None          # le fichier n'existe pas encore : normal
        if r.status_code != 200:
            raise RuntimeError(f"lecture {r.status_code}")
        j = r.json()
        df = _csv_de(j, h, repo)
        ratees.pop(fichier, None)
        return df, (None if _branche_prete() else j["sha"])
    except Exception as err:
        ratees[fichier] = True
        print(f"[github] lecture de {fichier} ratée ({err}) : écriture bloquée pour protéger l'historique", flush=True)
        return pd.DataFrame(), None


def gh_ecrire(fichier: str, df: pd.DataFrame, sha: str | None) -> bool:
    try:
        return _gh_ecrire(fichier, df, sha)
    except Exception as err:          # réseau : on n'écrit pas cette fois, l'app ne plante pas
        print(f"[github] écriture de {fichier} ratée : {err}", flush=True)
        return False


def _gh_ecrire(fichier: str, df: pd.DataFrame, sha: str | None) -> bool:
    import parallele
    if parallele.lecture_seule():
        return False                   # visiteur : ne touche jamais à ta bankroll ni à ta mémoire
    h, repo = _gh()
    if not h:
        return False
    if fichier.startswith("bankroll") and len(df):
        df = df.drop_duplicates()          # lignes strictement identiques : on en garde une seule (jamais tronqué)
        if ui.PAUSE_MISES:                 # dernière barrière : comparé avec le fichier vraiment enregistré
            df = ui.sans_nouveaux_paris(gh_lire(fichier)[0], df)
    if _lectures_ratees().get(fichier):
        print(f"[github] {fichier} pas sauvegardé : la dernière lecture a raté", flush=True)
        return False
    body = {"message": f"{fichier} {datetime.now(TZ):%Y-%m-%d %H:%M}",
            "content": base64.b64encode(df.to_csv(index=False).encode()).decode()}
    if _branche_prete():
        body["branch"] = BRANCHE
    if sha:
        body["sha"] = sha
    r = requests.put(f"https://api.github.com/repos/{repo}/contents/{fichier}",
                     headers=h, json=body, timeout=30)
    if sha and (r.status_code == 409 or (r.status_code == 422 and "sha" in r.text)):
        # sha périmé (une autre visite vient d'écrire) : on relit et on réessaie.
        # Sans sha (fichier jamais lu), on n'écrase rien.
        g = requests.get(f"https://api.github.com/repos/{repo}/contents/{fichier}", headers=h,
                         params={"ref": BRANCHE} if _branche_prete() else None, timeout=30)
        if g.status_code == 200:
            body["sha"] = g.json().get("sha")
            if fichier.startswith("bankroll"):     # 22 déc. : ne jamais écraser ce que l'autre passage vient d'écrire
                base = _BASES.get((fichier, sha))
                if base is None:
                    print(f"[github] {fichier} : conflit sans base connue, rien n'est écrit", flush=True)
                    return False
                df = ui.fusionner(base, _csv_de(g.json(), h, repo), df)
                body["content"] = base64.b64encode(df.to_csv(index=False).encode()).decode()
                print(f"[github] {fichier} : deux passages en même temps, versions fusionnées", flush=True)
            r = requests.put(f"https://api.github.com/repos/{repo}/contents/{fichier}", headers=h, json=body, timeout=30)
    if r.status_code not in (200, 201):
        print(f"[github] écriture de {fichier} refusée : {r.status_code} {r.text[:200]}", flush=True)
    return r.status_code in (200, 201)


@st.cache_resource(ttl=6 * 3600, show_spinner=False)
def etat_github() -> tuple[bool, str]:
    """Vérifie que l'app peut lire ET écrire dans ton GitHub (sinon : pas de résultats, pas de mémoire)."""
    tok, repo = secret("GITHUB_TOKEN"), secret("GITHUB_REPO")
    if not tok:
        return False, "La ligne GITHUB_TOKEN manque dans les Secrets de Streamlit."
    if not repo:
        return False, 'La ligne GITHUB_REPO = "MrWooodz61/Nhl-bot" manque dans les Secrets de Streamlit.'
    tok, repo = str(tok).strip(), str(repo).strip()
    h = {"Authorization": f"Bearer {tok}"}
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}", headers=h, timeout=20)
    except requests.RequestException:
        return True, ""    # GitHub injoignable pour l'instant : on ne s'alarme pas
    if r.status_code == 401:
        return False, "GitHub refuse le jeton (GITHUB_TOKEN) : il est mal copié, incomplet ou expiré."
    if r.status_code == 404:
        return False, (f"GitHub ne trouve pas le dépôt « {repo} » avec ce jeton. Vérifie que GITHUB_REPO est "
                       "exactement MrWooodz61/Nhl-bot (3 « o » dans Wooodz) et que le jeton a accès au dépôt Nhl-bot.")
    if r.status_code != 200:
        return False, f"GitHub répond {r.status_code} : {r.text[:150]}"
    # test d'écriture
    if not _branche_prete():
        return False, ("Impossible de créer la branche « donnees » dans ton GitHub. Le jeton doit avoir "
                       "Contents en « Read and write ».")
    chemin = f"https://api.github.com/repos/{repo}/contents/etat_app.txt"
    sha = None
    g = requests.get(chemin, headers=h, params={"ref": BRANCHE}, timeout=20)
    if g.status_code == 200:
        sha = g.json().get("sha")
    body = {"message": "test de connexion de l'app", "branch": BRANCHE,
            "content": base64.b64encode(f"OK {datetime.now(TZ):%Y-%m-%d %H:%M}".encode()).decode()}
    if sha:
        body["sha"] = sha
    w = requests.put(chemin, headers=h, json=body, timeout=20)
    if w.status_code in (200, 201):
        return True, ""
    if w.status_code == 403:
        return False, ("Le jeton peut lire mais PAS écrire. Dans GitHub, il faut mettre la permission "
                       "Contents sur « Read and write » pour le dépôt Nhl-bot.")
    return False, f"Écriture refusée par GitHub ({w.status_code}) : {w.text[:150]}"


def journal_lire():
    return gh_lire("journal_paris_lnh.csv")


def journal_ecrire(df, sha):
    return gh_ecrire("journal_paris_lnh.csv", df, sha)


# ---------------------------------------------------------------- totaux, puck line, bankroll

def proba_vers_us(p):
    if p is None or p <= 0 or p >= 1:
        return None
    d = 1 / p
    return round(-100 / (d - 1)) if d < 2 else round((d - 1) * 100)


def cote_min_us(p, edge_min):
    return proba_vers_us(min(0.999, p / (1 + ui.seuil_affiche(edge_min))))


def nom_court(nom: str) -> str:   # "Nick Suzuki" -> "n. suzuki" (format des boxscores LNH)
    parts = nom.split()
    return f"{parts[0][0]}. {' '.join(parts[1:])}".lower() if len(parts) > 1 else nom.lower()


def distribution(saison, dom, vis, g_dom, g_vis, p_dom_prol, fat_dom=False, fat_vis=False, xg=None):
    """Proba de chaque score final (Poisson) ; égalité -> +1 but au gagnant en prolongation."""
    moy_d, moy_v = saison["bd"].mean(), saison["bv"].mean()
    moy = (moy_d + moy_v) / 2

    def ratios(eq):
        pour = list(saison.loc[saison["dom"] == eq, "bd"]) + list(saison.loc[saison["vis"] == eq, "bv"])
        contre = list(saison.loc[saison["dom"] == eq, "bv"]) + list(saison.loc[saison["vis"] == eq, "bd"])
        n = len(pour)
        return ((sum(pour) + PRIOR_MATCHS * moy) / ((n + PRIOR_MATCHS) * moy),
                (sum(contre) + PRIOR_MATCHS * moy) / ((n + PRIOR_MATCHS) * moy))

    att_d, def_d = ratios(dom)
    att_v, def_v = ratios(vis)
    # Buts attendus (MoneyPuck) : moitié-moitié avec les vrais buts (plus stable, moins de chance)
    if xg and dom in xg and vis in xg and len(xg) >= 20:
        mf = sum(v["xgf"] for v in xg.values()) / len(xg)
        ma = sum(v["xga"] for v in xg.values()) / len(xg)
        w = 0.5
        att_d = (1 - w) * att_d + w * xg[dom]["xgf"] / mf
        def_d = (1 - w) * def_d + w * xg[dom]["xga"] / ma
        att_v = (1 - w) * att_v + w * xg[vis]["xgf"] / mf
        def_v = (1 - w) * def_v + w * xg[vis]["xga"] / ma
    lam_d = max(0.5, moy_d * att_d * def_v - g_vis)
    lam_v = max(0.5, moy_v * att_v * def_d - g_dom)
    # équipe fatiguée (2e match en 2 soirs) : marque ~3 % de moins et en accorde ~3 % de plus
    lam_d *= (0.97 if fat_dom else 1.0) * (1.03 if fat_vis else 1.0)
    lam_v *= (0.97 if fat_vis else 1.0) * (1.03 if fat_dom else 1.0)
    import math
    fd = [math.exp(-lam_d) * lam_d ** k / math.factorial(k) for k in range(13)]
    fv = [math.exp(-lam_v) * lam_v ** k / math.factorial(k) for k in range(13)]
    out = {}
    for a in range(13):
        for b in range(13):
            p = fd[a] * fv[b]
            if a == b:
                out[(a + 1, b)] = out.get((a + 1, b), 0) + p * p_dom_prol
                out[(a, b + 1)] = out.get((a, b + 1), 0) + p * (1 - p_dom_prol)
            else:
                out[(a, b)] = out.get((a, b), 0) + p
    return out


@st.cache_data(ttl=60, show_spinner=False)
def etat_matchs(jour: str) -> dict:
    sc = get_json(f"{NHL}/score/{jour}") or {}
    if not sc.get("games"):
        raise RuntimeError("scores LNH non reçus")   # échec : on ne garde PAS ce résultat vide en mémoire
    return {f"{g['awayTeam']['abbrev']} @ {g['homeTeam']['abbrev']}": g.get("gameState") for g in sc.get("games", [])}


@parallele_.en_arriere_plan(ttl=15 * 60, texte="Totaux et puck line…")
def cotes_totaux(cle: str, matchs: tuple[tuple[str, str, str, str], ...]) -> pd.DataFrame:
    evts = get_json(f"{PROPLINE}/events", {"apiKey": cle}) or []
    import parallele
    getj = parallele.avance(get_json, [
        (f"{PROPLINE}/events/{e['id']}/odds", {"apiKey": cle, "markets": "totals,spreads"})
        for e in [e for vis_, dom_, nv_, nd_ in matchs for e in evts if isinstance(e, dict)
                   and nhl.norm(e.get("home_team", "")) == nhl.norm(nd_) and nhl.norm(e.get("away_team", "")) == nhl.norm(nv_)]])
    lignes = []
    for vis, dom, nom_vis, nom_dom in matchs:
        ev = next((e for e in evts if nhl.norm(e.get("home_team", "")) == nhl.norm(nom_dom)
                   and nhl.norm(e.get("away_team", "")) == nhl.norm(nom_vis)), None)
        if not ev:
            continue
        data = getj(f"{PROPLINE}/events/{ev['id']}/odds", {"apiKey": cle, "markets": "totals,spreads"}) or {}
        for bk in data.get("bookmakers", []):
            for mk in bk.get("markets", []):
                for o in mk.get("outcomes", []):
                    if o.get("price") is None or o.get("point") is None:
                        continue
                    if o.get("description"):   # total d'UNE équipe (ex. 3.5 buts) : pas le total du match
                        continue
                    if mk["key"] == "totals":
                        sel = "Plus" if str(o["name"]).lower() == "over" else "Moins"
                    elif mk["key"] == "spreads":
                        n = nhl.norm(o["name"])
                        sel = dom if n == nhl.norm(nom_dom) else vis if n == nhl.norm(nom_vis) else None
                        if not sel:
                            continue
                    else:
                        continue
                    lignes.append({"match": f"{vis} @ {dom}", "dom": dom, "vis": vis, "book": bk.get("key"),
                                   "marche": mk["key"], "sel": sel, "point": float(o["point"]), "cote": o["price"]})
    return pd.DataFrame(lignes)


def stats_joueur(box, joueur):
    cible = nom_court(joueur)
    for cote in ("homeTeam", "awayTeam"):
        for groupe in ("forwards", "defense", "goalies"):
            for pl in (box or {}).get("playerByGameStats", {}).get(cote, {}).get(groupe, []):
                if pl.get("name", {}).get("default", "").lower() == cible:
                    return pl
    return None


def regler(r, g, box):
    bd, bv = g["homeTeam"]["score"], g["awayTeam"]["score"]
    dom = g["homeTeam"]["abbrev"]
    sel = str(r["selection"])
    if r["marche"] == "Gagnant":
        res = 1 if (sel == dom) == (bd > bv) else -1
    elif r["marche"] == "Total":
        diff = (bd + bv) - float(r["point"])
        res = 0 if diff == 0 else (1 if (diff > 0) == sel.startswith("Plus") else -1)
    elif r["marche"] == "Puck line":
        eq = sel.split()[0]
        v = ((bd - bv) if eq == dom else (bv - bd)) + float(r["point"])
        res = 0 if v == 0 else (1 if v > 0 else -1)
    else:
        pl = stats_joueur(box, str(r["joueur"]))
        if pl is None:
            return "Annulé", 0.0
        if str(pl.get("toi", "")).strip() in ("00:00", "0:00"):     # habillé mais jamais sur la glace : bet365 rembourse
            return "Annulé", 0.0
        stat = {"points_1plus": "points", "points_2plus": "points", "points_3plus": "points", "points": "points",
                "goals": "goals", "goals_2plus": "goals", "goals_3plus": "goals", "assists": "assists",
                "shots_on_goal": "sog", "power_play_points": "powerPlayPoints"}.get(r["marche"])
        if r["marche"] in ("goalie_saves", "total_saves"):
            val = (pl.get("shotsAgainst") or 0) - (pl.get("goalsAgainst") or 0)
        elif stat == "points" and "points" not in pl:
            val = (pl.get("goals") or 0) + (pl.get("assists") or 0)
        elif stat == "sog":
            val = pl.get("sog", pl.get("shots", 0)) or 0
        else:
            val = pl.get(stat, 0) or 0
        res = 1 if val > float(r["point"]) else -1
        if " moins de " in sel:                                     # 22 déc. (3.4) : l'autre côté du pari
            res = 0 if val == float(r["point"]) else -res
    if res == 1:
        return "Gagné", round(float(r["mise"]) * (cote_en_decimal(float(r["cote"])) - 1), 2)
    if res == 0:
        return "Remboursé", 0.0
    return "Perdu", -float(r["mise"])


# ---------------------------------------------------------------- page

aujourdhui = datetime.now(TZ).date()
cle = secret("PROPLINE_API_KEY")

# ---------------------------------------------------------------- propriétaire / visiteur
# Avec MOT_DE_PASSE dans les Secrets : sans le mot de passe, l'app est en « lecture seule »
# (pour Gab) : il voit les picks et les résultats, sans relancer d'analyse ni toucher à ta bankroll.
_mdp = secret("MOT_DE_PASSE")
_proprio = (not _mdp) or st.query_params.get("proprio") == str(_mdp) or st.session_state.get("proprio_ok", False)
# 20 déc. (demande de Jérémy) : SEUL le robot (?robot=1 en plus du mot de passe) analyse et utilise les
# requêtes PropLine / OddsPapi. Quand Jérémy ouvre l'app, il voit les résultats du robot sans rien dépenser.
_robot = _proprio and str(st.query_params.get("robot", "")) == "1"
st.session_state["lecture_seule"] = not _robot


def prechauffer(cle_):
    """Recharge en arrière-plan les données gratuites (saisons, gardiens, blessés, calendriers)
    de tous les sports, pour que changer de sport soit rapide. Les cotes (PropLine) ne sont pas
    préchargées : elles coûtent des requêtes de ton forfait."""
    import equipes
    import ufc
    jour = datetime.now(TZ).date().isoformat()
    etapes = [lambda: charger_saison(jour), lambda: rapports_du_jour(jour, False, cle_)]
    for sp in ("NFL", "NBA"):
        etapes += [lambda sp=sp: equipes.charger_saison(jour, sp, get_json),
                   lambda sp=sp: equipes.matchs_a_venir(jour, sp, get_json),
                   lambda sp=sp: equipes.blessures(sp, get_json)]
    etapes.append(lambda: ufc.historique(jour, get_json))
    for etape in etapes:
        try:
            etape()
        except Exception:
            pass


@st.cache_resource
def demarrer_prechauffage(cle_):
    import threading
    import memoire
    memoire.brancher(gh_lire, gh_ecrire)

    def boucle():
        time.sleep(20)                 # laisse la première page s'afficher d'abord
        while True:
            prechauffer(cle_)
            time.sleep(8 * 60)         # avant que les gardiens (10 min) expirent
    threading.Thread(target=boucle, daemon=True).start()
    return True


# Préchargement en arrière-plan désactivé : il se battait avec ton propre chargement (log du 17 déc.)
# demarrer_prechauffage(cle)

import ui
ui.style()
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre"]
ui.entete(f"{JOURS[aujourdhui.weekday()].capitalize()} {aujourdhui.day} {MOIS[aujourdhui.month - 1]}")
if ui.PAUSE_MISES:
    st.warning("⏸️ **Nouveaux paris en pause.** Le bot analyse et note, mais ne mise pas. Tes paris déjà pris continuent.")
if not _proprio:
    st.info("👀 **Mode lecture.** Tu vois les picks et les résultats du bot. Les cotes affichées sont "
            "celles de la dernière analyse de Jérémy.")
    with st.expander("🔑 Je suis le propriétaire"):
        _essai = st.text_input("Mot de passe", type="password", key="mdp_essai")
        if _essai:
            if _essai == str(_mdp):
                st.session_state["proprio_ok"] = True
                st.query_params["proprio"] = _essai     # garde l'accès dans l'adresse (pour ton icône)
                st.rerun()
            else:
                st.error("Mauvais mot de passe.")
if _proprio and not _robot:
    st.caption("🤖 Le robot fait les analyses (8 h, 11 h, 14 h, 17 h, 20 h, 23 h, 2 h et juste avant chaque match). "
               "Ici, tu vois ses derniers picks : ça ne dépense aucune requête.")
_gh_ok, _gh_msg = etat_github() if _proprio else (True, "")
if not _gh_ok:
    st.error("🔴 **L'app ne peut pas sauvegarder dans ton GitHub.** C'est pour ça que tes résultats disparaissent "
             f"et que tout se recharge au complet à chaque fois.\n\n**Problème :** {_gh_msg}")

SPORTS_MENU = ["🏀 NBA", "🏒 LNH", "🏈 NFL", "📊 Bilan"]
# ?sport=NFL dans l'adresse : ouvre directement ce sport (sert au robot qui passe chaque heure)
_sp_url = str(st.query_params.get("sport", "")).upper()
if _sp_url == "UFC":                     # 1er janv. : caché du menu, mais le robot l'ouvre encore (et le bouton dans le Bilan)
    SPORTS_MENU.insert(3, "🥊 UFC")
_defaut = next((x for x in SPORTS_MENU if _sp_url and _sp_url in x.upper()), "🏀 NBA")
try:
    sport = st.segmented_control("Sport", SPORTS_MENU, default=_defaut, label_visibility="collapsed") or _defaut
except AttributeError:   # vieille version de Streamlit
    sport = st.radio("Sport", SPORTS_MENU, horizontal=True, label_visibility="collapsed")
st.session_state["choisir_mon_site"] = choisir_mon_site
st.session_state["jouable"] = jouable
ui.etape("menu")
import simple  # noqa: E402
if sport != "📊 Bilan":
    simple.page_top3(gh_lire, aujourdhui.isoformat())
if sport == "📊 Bilan":
    # Bilan des 4 sports ensemble : misé, profit, ROI, réussite
    fichiers = {"🏒 LNH": "bankroll_lnh.csv", "🏈 NFL": "bankroll_nfl.csv",
                "🏀 NBA": "bankroll_nba.csv", "🥊 UFC": "bankroll_ufc.csv"}
    # 21 déc. : phrase d'accueil pour quelqu'un qui découvre l'app ; le choix « archives » descend dans les détails
    ui.bandeau("💡 Argent fictif. Le bot commence à 1 000 $ par sport (depuis le 21 déc.) et mise seulement quand il "
               "voit un avantage avec une vraie cote bet365.")
    _VUES = ["Depuis le nouveau départ (21 déc.)", "Archives : tout l'historique"]
    _vue = st.session_state.get("bilan_vue", _VUES[0])
    _seul_v2 = str(_vue).startswith("Depuis")
    morceaux, lignes = [], []
    for nom, f in fichiers.items():
        b, _ = gh_lire(f)
        if b.empty or "statut" not in b:
            continue
        for c_ in ("date", "match", "marche", "selection", "point", "cote", "cote_matin", "cote_finale", "mise", "gain",
                   "modele", "p_fermeture", "methode"):
            if c_ not in b:
                b[c_] = np.nan
        b = b.assign(sport=nom)[["date", "match", "marche", "selection", "point", "cote", "cote_matin", "cote_finale", "mise",
                                 "statut", "gain", "sport", "modele", "p_fermeture", "methode"]]
        if _seul_v2:
            b = ui.depuis_v2(b)      # 21 déc. : nouveau départ (les paris d'avant sont dans les archives)
        morceaux.append(b)
        fini_ = b[b["statut"].isin(["Gagné", "Perdu"])]
        mise_ = fini_["mise"].astype(float).sum()
        gain_ = b[b["statut"].isin(["Gagné", "Perdu", "Remboursé"])]["gain"].astype(float).sum()
        lignes.append({"Sport": nom, "Fiche": f"{(fini_['statut'] == 'Gagné').sum()}-{(fini_['statut'] == 'Perdu').sum()}",
                       "Réussite": f"{(fini_['statut'] == 'Gagné').mean():.0%}" if len(fini_) else "—",
                       "Misé": f"{mise_:.0f} $",
                       "Profit": f"{gain_:+.2f} $".replace(".", ","),
                       "ROI": f"{gain_ / mise_:+.1%}" if mise_ else "—",
                       "CLV": (lambda c: f"{c[0]:+.1%} ({c[1]}/{c[2]})" if c[2] else "—")(ui.clv(fini_))})
    try:                            # 1er janv. : le Bilan court en haut, tout le reste dans « Détails avancés »
        _sol = pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame()
        if not _seul_v2:            # la bankroll compte toujours depuis le 21 déc., même quand les archives sont ouvertes
            _sol = pd.concat([ui.depuis_v2(gh_lire(f)[0]).assign(sport=n) for n, f in fichiers.items()], ignore_index=True)
        simple.page_bilan(gh_lire, BANKROLL_DEPART, {s_: v_ for s_, v_, _ in ui.bankrolls(
            ui.tableau_dollars(_sol, aujourdhui.isoformat())[0], ["🏀 NBA", "🏒 LNH", "🏈 NFL"], BANKROLL_DEPART)})
    except Exception as err:
        print(f"[bilan court] {type(err).__name__} : {err}", flush=True)
        st.warning("Le bilan court a rencontré une erreur. Les détails sont plus bas.")
    _avance = st.expander("📈 Détails avancés (paris en dollars, méthodes, types, historique, UFC)", expanded=False)
    _avance.__enter__()
    if st.button("🥊 Ouvrir la page UFC"):
        st.query_params["sport"] = "UFC"
        st.rerun()
    ui.paris_en_dollars(pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame(),
                        aujourdhui.isoformat(), bankroll_depart=BANKROLL_DEPART if _seul_v2 else None,
                        sports=list(fichiers))
    _tout_clo = pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame()
    if morceaux:                    # 22 déc. : CLV (prix pris vs chances du marché juste avant le match)
        _tous = pd.concat(morceaux, ignore_index=True)
        _tous = _tous[~_tous["statut"].astype(str).str.startswith(("Suivi", "Retiré"))]
        _c = ui.clv(_tous[pd.to_numeric(_tous["p_fermeture"], errors="coerce").notna()])
        if _c[2]:
            st.caption(f"📐 CLV moyen : {_c[0]:+.1%} sur {_c[2]} paris ({_c[1]} au-dessus du prix juste à la "
                       "fermeture). Positif = le bot prend de meilleures cotes que le marché juste avant le match : "
                       "c'est le meilleur signe à long terme, plus fiable que le profit sur peu de paris.")
        else:
            st.caption("📐 CLV : pas encore mesuré (les chances du marché juste avant le match sont notées "
                       "depuis le 22 déc.).")
    try:                            # 24 déc. : chaque pari contre la dernière cote de Pinnacle (cloture.py, le matin)
        ui.afficher_contre_pinnacle(_tout_clo, gh_lire("cloture_pinnacle.csv")[0])
    except Exception as err:
        print(f"[contre pinnacle] {type(err).__name__} : {err}", flush=True)
    try:                            # 27 déc. : toutes les méthodes côte à côte (affichage seulement)
        _sp3 = ("NBA", "LNH", "NFL")
        ui.afficher_methodes({s_: gh_lire(f"bankroll_{s_.lower()}.csv")[0] for s_ in _sp3},
                             {s_: gh_lire(f"bonnes_chances_{s_.lower()}.csv")[0] for s_ in _sp3}, gh_lire("cloture_pinnacle.csv")[0])
    except Exception as err:
        print(f"[methodes] {type(err).__name__} : {err}", flush=True)
    ui.afficher_analyses(gh_lire, aujourdhui.isoformat())
    st.radio("Quels paris?", _VUES, horizontal=True, key="bilan_vue")
    if _seul_v2:
        st.caption("Depuis le nouveau départ à 1000 $ le 21 décembre : tous les paris qui passent les filtres (max 2 par "
                   "match, 1 par joueur), seulement avec une vraie cote bet365. Les anciens paris sont dans les archives.")
    ui.bandeau("Bilan des 4 sports ensemble. Chaque sport a aussi son onglet Résultats.")
    if morceaux:   # ligne Total : les 4 sports additionnés
        t_ = pd.concat(morceaux, ignore_index=True)
        f_ = t_[t_["statut"].isin(["Gagné", "Perdu"])]
        m_ = f_["mise"].astype(float).sum()
        g_ = t_[t_["statut"].isin(["Gagné", "Perdu", "Remboursé"])]["gain"].astype(float).sum()
        lignes.append({"Sport": "TOTAL", "Fiche": f"{(f_['statut'] == 'Gagné').sum()}-{(f_['statut'] == 'Perdu').sum()}",
                       "Réussite": f"{(f_['statut'] == 'Gagné').mean():.0%}" if len(f_) else "—",
                       "Misé": f"{m_:.0f} $",
                       "Profit": f"{g_:+.2f} $".replace(".", ","),
                       "ROI": f"{g_ / m_:+.1%}" if m_ else "—",
                       "CLV": (lambda c: f"{c[0]:+.1%} ({c[1]}/{c[2]})" if c[2] else "—")(ui.clv(f_))})
    if lignes:
        st.markdown("**Par sport**")
        st.dataframe(pd.DataFrame(lignes), hide_index=True, width="stretch")
    tout = pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame()
    if not tout.empty:
        # Chaque type de pari a son propre bilan : gagner sur les matchs ne prouve rien pour les props
        def type_de(m):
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
            return "Props"                 # tout le reste = props de joueurs
        t2 = tout.assign(type_pari=tout["marche"].map(type_de))
        lignes_t = []
        for tp, d in t2.groupby("type_pari"):
            f_ = d[d["statut"].isin(["Gagné", "Perdu"])]
            if f_.empty:
                continue
            m_ = f_["mise"].astype(float).sum()
            g_ = d[d["statut"].isin(["Gagné", "Perdu", "Remboursé"])]["gain"].astype(float).sum()
            lignes_t.append({"Type": tp, "Fiche": f"{(f_['statut'] == 'Gagné').sum()}-{(f_['statut'] == 'Perdu').sum()}",
                             "Misé": f"{m_:.0f} $", "Profit": f"{g_:+.2f} $".replace(".", ","),
                             "ROI": f"{g_ / m_:+.1%}" if m_ else "—",
                             "CLV": (lambda c: f"{c[0]:+.1%} ({c[1]}/{c[2]})" if c[2] else "—")(ui.clv(f_))})
        if lignes_t:
            st.markdown("**Par type de pari**")
            st.dataframe(pd.DataFrame(lignes_t), hide_index=True, width="stretch")
            st.caption("Chaque type se juge seul : il faut environ 100 paris réglés d'un type avant de conclure "
                       "qu'il est rentable. Les paris retirés ne comptent nulle part.")
    if not tout.empty:
        sv = tout[tout["statut"].astype(str).str.startswith("Suivi")]
        if len(sv):
            st.markdown("**👀 Paris suivis (proches, pas misés), tous les sports**")
            ui.bilan_suivis(sv)
    ui.historique_par_jour(tout)
    st.markdown("**Tous les sports**")
    ui.page_resultats(ui.sans_suivis(tout), "📊", secret("GITHUB_TOKEN") is not None, BANKROLL_DEPART)
    _avance.__exit__(None, None, None)
    st.stop()
if sport != "🏒 LNH":
    if not cle:
        st.error("Ajoute PROPLINE_API_KEY dans les Secrets de l'app.")
        st.stop()
    try:
        if sport == "🥊 UFC":
            import ufc
            ufc.page(cle, get_json, gh_lire, gh_ecrire, secret)
        else:
            import equipes
            equipes.page(cle, get_json, gh_lire, gh_ecrire, secret, sp=sport.split()[-1])
            if sport == "🏀 NBA":
                simple.noter(gh_lire, gh_ecrire, get_json, NHL, datetime.now(TZ), "NBA")
    except Exception as err:   # affiche l'erreur au lieu de planter en silence
        st.error(f"La page {sport} a rencontré une erreur. Fais une capture et envoie-la à Claude.")
        st.exception(err)
    ui.etape(None)
    st.stop()

reglages = st.expander("⚙️ Réglages")
with reglages:
    poids = st.slider("Poids de ton modèle", 0.0, 1.0, 0.15, 0.05,
                      help="Sert seulement à l'ancienne méthode des props (suivi). Paris de match : 100 % marché.")
    avec_props = st.toggle("Player props", value=True, help="Activé par défaut. Désactive-le si tes requêtes PropLine baissent trop.",
                           disabled=not _proprio) and _proprio
with reglages:
    st.caption("Les cotes se mettent à jour toutes seules aux 15 minutes, les gardiens et blessés aux 30 minutes, "
               "la saison aux 6 heures. Ce bouton force la mise à jour des cotes maintenant.")
    if st.button("Mettre les cotes à jour maintenant", key="maj_lnh"):
        for f in (cotes_du_jour, cotes_totaux, etat_matchs, rapports_du_jour):
            f.clear()
        st.rerun()
    # ---- Test OddsPapi : les vraies cotes bet365 ? (plan gratuit : 250 requêtes par MOIS)
    _cle_op = secret("ODDSPAPI_KEY")
    if _proprio and _cle_op:
        st.markdown("**🧪 Test des cotes bet365 (OddsPapi)**")
        try:
            import oddspapi as _op
            _u = _op.utilisees_ce_mois()
            st.caption(f"📊 Requêtes OddsPapi ce mois-ci : **{_u} sur {_op.LIMITE_MOIS}** "
                       f"(il en reste {max(0, _op.LIMITE_MOIS - _u)}). Le bot s'arrête tout seul 5 avant la limite.")
        except Exception:
            pass
        st.caption("Compare ces cotes avec ton app bet365. 1re fois : environ 4 requêtes, ensuite 1 par test. "
                   "Ton plan gratuit en a 250 par mois.")
        _sp_op = st.radio("Sport à tester", ["LNH", "NBA", "NFL"], horizontal=True, key="op_sport")
        if st.button("Tester maintenant", key="op_test"):
            try:
                import oddspapi
                _lg, _res = oddspapi.tester(_cle_op, _sp_op)
                st.write(f"Ligue : {_res['ligue']} · {_res['matchs']} matchs · sites reçus : "
                         f"{', '.join(_res['sites']) or 'aucun'} · {_res['marchés']} cotes de totaux · {_res['props']} cotes de props "
                         f"· {_res['requêtes']} requête(s) utilisée(s)")
                if _res.get("types"):
                    st.caption("Marchés de match reçus (type / période : nombre de cotes) : "
                               + " · ".join(f"{k} : {v}" for k, v in _res["types"].items()))
                if _lg:
                    st.dataframe(pd.DataFrame(_lg), hide_index=True, width="stretch")
                else:
                    st.warning("Aucune cote de bet365 reçue pour ce sport.")
            except Exception as _err:
                st.error(f"Le test n'a pas marché : {_err}")

if not cle:
    st.error("Ajoute PROPLINE_API_KEY dans les Secrets de l'app.")
    st.stop()

import memoire as _mem  # noqa: E402
_mem.brancher(gh_lire, gh_ecrire)     # la mémoire GitHub (compteur OddsPapi, caches) est prête dès le début
ui.etape("LNH saison")
saison, departs = charger_saison(aujourdhui.isoformat())
if saison.empty:
    st.error("Impossible de charger la saison depuis l'API de la NHL. Réessaie plus tard.")
    st.stop()
ui.etape("LNH modèle")
forces, adv, sigma, effets, noms = construire_modele(saison, departs)
# Buts attendus (MoneyPuck) : moitié du modèle. Si le site ne répond pas, on garde le modèle d'avant.
import moneypuck  # noqa: E402
_xg = moneypuck.equipes(aujourdhui)
forces = moneypuck.forces_melangees(forces, _xg)
# Équipes qui ont joué hier (2e match en 2 soirs ce soir) : un peu moins fortes
_hier = (aujourdhui - timedelta(days=1)).isoformat()
_s_hier = saison[saison["date"].astype(str) == _hier]
fatigue = set(_s_hier["dom"]) | set(_s_hier["vis"])
fat = lambda eq: FATIGUE_B2B if eq in fatigue else 0.0

ui.etape("LNH gardiens")
@st.cache_resource
def _echecs_lnh():
    return {"t": 0.0}


try:
    if time.time() - _echecs_lnh()["t"] < 90:      # échec il y a moins de 90 s : on n'insiste pas tout de suite
        raise RuntimeError("attente")
    reps, restantes = rapports_du_jour(aujourdhui.isoformat(), avec_props, cle)
except RuntimeError as err:
    if str(err) != "attente":
        _echecs_lnh()["t"] = time.time()
    st.warning("Le site de la LNH est surchargé et n'a pas envoyé l'horaire du jour. "
               "Réessaie dans une minute : rafraîchis la page.")
    st.stop()
if not reps:
    st.info("Aucun match de la LNH aujourd'hui.")
    st.stop()

# Gardiens confirmés par Daily Faceoff (si leur page répond ; sinon on garde l'estimation du bot)
try:
    import dfo
    n_conf = dfo.appliquer(reps, aujourdhui.isoformat())
except Exception as err:   # Daily Faceoff ne doit jamais faire planter l'app
    print(f"[dailyfaceoff] erreur : {err}", flush=True)
    n_conf = 0
# 22 déc. : part du temps d'avantage numérique de chaque joueur (testé : améliore « 1 point ou plus »).
# Seul le robot lit les nouveaux matchs ; les visiteurs utilisent ce qui est déjà gardé dans GitHub.
@st.cache_data(ttl=20 * 60, show_spinner=False)
def parts_an(jour: str, equipes: tuple) -> dict:
    import an_lnh
    import parallele
    try:
        cache, sha = gh_lire(an_lnh.FICHIER)
        if not parallele.lecture_seule():
            sai, _ = gh_lire("cache_saison_lnh.csv")
            cache, change = an_lnh.mettre_a_jour(cache, sai, set(equipes), get_json, en_parallele)
            if change:
                gh_ecrire(an_lnh.FICHIER, cache, sha)
        return an_lnh.parts(cache)
    except Exception as err:      # ne doit jamais faire planter l'app : on garde l'ancienne méthode
        print(f"[avantage numérique] erreur : {err}", flush=True)
        return {}


_parts_an = parts_an(aujourdhui.isoformat(), tuple(sorted({t.abbrev for m in reps for t in (m.away, m.home)})))
partant = {}
for m in reps:
    for t in (m.away, m.home):
        gid = next((g.player_id for g in t.goalies if g.name == t.probable_goalie), None)
        partant[t.abbrev] = (t.probable_goalie, effets.get(gid, 0.0), t.goalie_confidence)

ui.etape("LNH cotes")
cotes = cotes_du_jour(cle, tuple((m.away.abbrev, m.home.abbrev, m.away.name, m.home.name) for m in reps))
tot = cotes_totaux(cle, tuple((m.away.abbrev, m.home.abbrev, m.away.name, m.home.name) for m in reps))
cotes = ui.nettoyer_cotes(cotes, ["match", "equipe"])
tot = ui.nettoyer_cotes(tot, ["match", "marche", "sel", "point"])
with reglages:
    mon_site = choisir_mon_site(list(cotes["book"] if not cotes.empty else []) + list(tot["book"] if not tot.empty else []),
                                "site_lnh")
mes_sites = set()
_prochain = None                       # 23 déc. : prochain match (un match de 15 h 10 ou avant = lecture bet365 environ 1 h 15 avant)
for m_ in reps:
    try:
        _h = datetime.combine(aujourdhui, datetime.strptime(str(m_.start_local)[:5], "%H:%M").time(), tzinfo=TZ)
    except ValueError:
        continue                       # heure illisible : ce match ne compte pas, le reste continue
    if _h > datetime.now(TZ) and (_prochain is None or _h < _prochain):
        _prochain = _h
# Cotes Pinnacle (le site le plus précis, via OddsPapi) : pour mieux estimer la vraie probabilité du marché
try:
    import oddspapi as _opp
    _pin = _opp.gagnants(secret("ODDSPAPI_KEY"), "LNH", "pinnacle", prochain=_prochain) \
        if mon_site and "bet365" in str(mon_site).lower() else []
except Exception:
    _pin = []
_nom_eq = {t.abbrev: t.name for m_ in reps for t in (m_.home, m_.away)}

# --- calcul des paris
import equipes
lignes_journal, paris = [], []
for m in reps:
    vis, dom = m.away.abbrev, m.home.abbrev
    match = f"{vis} @ {dom}"
    c = cotes[cotes["match"] == match] if not cotes.empty else pd.DataFrame()
    if c.empty or dom not in set(c["equipe"]) or vis not in set(c["equipe"]):
        continue
    pm = {e: c[c["equipe"] == e]["cote"].apply(cote_en_proba).mean() for e in (dom, vis)}
    pm_dom = pm[dom] / (pm[dom] + pm[vis])
    if _pin:
        pm_dom = _opp.avec_pinnacle(pm_dom, _opp.proba_pinnacle(_pin, "h2h", _nom_eq.get(dom, dom), _nom_eq.get(vis, vis), True))
    meilleure = {e: meilleure_ligne(c[c["equipe"] == e], mes_sites) for e in (dom, vis)}
    if any(v is None for v in meilleure.values()):
        continue
    if dom not in forces or vis not in forces:
        continue
    p_mod_dom = proba(forces[dom] - forces[vis] + adv + K_GARDIEN * (partant[dom][1] - partant[vis][1])
                      - fat(dom) + fat(vis), sigma)
    p_dom = melanger(pm_dom, p_mod_dom, equipes.poids_match("LNH", poids))
    for eq, p, p_m in ((dom, p_dom, pm_dom), (vis, 1 - p_dom, 1 - pm_dom)):
        cote = float(meilleure[eq]["cote"])
        paris.append({"Heure": m.start_local, "Match": match, "Pari": eq, "Gardien": partant[eq][0],
                      "Confiance gardien": partant[eq][2], "Cote": int(cote), "Book": meilleure[eq]["book"],
                      "Marché": p_m, "Bot": p, "Écart": p - p_m, "Valeur espérée": p * cote_en_decimal(cote) - 1})
    lignes_journal.append({"date": aujourdhui.isoformat(), "match": match, "dom": dom, "vis": vis,
                           "gardien_dom": partant[dom][0], "gardien_vis": partant[vis][0],
                           "p_marche_dom": round(pm_dom, 4), "p_modele_dom": round(p_mod_dom, 4),
                           "cote_dom": int(meilleure[dom]["cote"]), "cote_vis": int(meilleure[vis]["cote"]),
                           "enregistre": datetime.now(TZ).strftime("%H:%M")})

# --- Top picks : gagnant + totaux + puck line + props
ui.etape("LNH picks")
try:
    etats = etat_matchs(aujourdhui.isoformat())
except RuntimeError:
    etats = {}
if etats:
    pas_commence = {m for m, e in etats.items() if e in ("FUT", "PRE")}
else:
    # Le site de la LNH n'a pas répondu (log du 18 déc. : tous les picks disparaissaient) :
    # on se fie à l'heure de début de chaque match
    maintenant = datetime.now(TZ).strftime("%H:%M")
    pas_commence = {f"{m.away.abbrev} @ {m.home.abbrev}" for m in reps if str(m.start_local) > maintenant}
candidats = []
for p in paris:
    candidats.append({"Match": p["Match"], "Heure": p["Heure"], "type": "équipe", "Marché": "Gagnant",
                      "Sélection": p["Pari"], "point": None, "joueur": None, "Cote": p["Cote"], "Book": p["Book"],
                      "marche_brut": "h2h", "sel_brut": p["Pari"],
                      "p_marche": p["Marché"], "p_bot": p["Bot"]})

heures = {f"{m.away.abbrev} @ {m.home.abbrev}": m.start_local for m in reps}

# Buts prévus de chaque match (même sans cote ni pari) : même calcul que les totaux et la puck line
buts_prevus = []
for _m in reps:
    try:
        _d, _v = _m.home.abbrev, _m.away.abbrev
        if _d not in forces or _v not in forces:
            continue
        _pp = proba(forces[_d] - forces[_v] + adv - fat(_d) + fat(_v), sigma)
        _dist = distribution(saison, _d, _v, partant.get(_d, (None, 0.0))[1], partant.get(_v, (None, 0.0))[1],
                             _pp, _d in fatigue, _v in fatigue, _xg)
        _plus = lambda x: sum(p_ for (a_, b_), p_ in _dist.items() if a_ + b_ > x)
        buts_prevus.append({"Heure": _m.start_local, "Match": f"{_v} @ {_d}",
                            "buts_vis": sum(b_ * p_ for (a_, b_), p_ in _dist.items()),
                            "buts_dom": sum(a_ * p_ for (a_, b_), p_ in _dist.items()),
                            "Total prévu": sum((a_ + b_) * p_ for (a_, b_), p_ in _dist.items()),
                            "Plus de 5.5": _plus(5.5), "Plus de 6.5": _plus(6.5),
                            "Gardiens (vis. / dom.)": f"{partant.get(_v, ('?',))[0] or '?'} / {partant.get(_d, ('?',))[0] or '?'}"})
    except Exception as _e:
        print(f"[buts prévus] {_m.away.abbrev} @ {_m.home.abbrev} : {_e}", flush=True)
if not tot.empty:
    for match, gm in tot.groupby("match"):
        dom, vis = gm["dom"].iloc[0], gm["vis"].iloc[0]
        if dom not in forces or vis not in forces:
            continue
        p_prol = proba(forces[dom] - forces[vis] + adv - fat(dom) + fat(vis), sigma)
        dist = distribution(saison, dom, vis, partant.get(dom, (None, 0.0))[1], partant.get(vis, (None, 0.0))[1], p_prol,
                            dom in fatigue, vis in fatigue, _xg)
        total_prevu = sum((a + b) * v for (a, b), v in dist.items())
        principale = ui.ligne_principale(gm, dom)
        for (marche, pa), gp in gm.assign(pa=ui.cle_ligne(gm, dom)).groupby(["marche", "pa"]):
            sels = sorted(gp["sel"].unique())
            if len(sels) != 2:
                continue
            if principale.get(marche) != pa:
                continue                # ligne alternative ou total d'équipe : on ne garde que la ligne principale
            # garde-fou : une ligne loin du match complet = total d'équipe ou de période, pas comparable
            if marche == "totals" and abs(pa - total_prevu) > 2.0:
                continue
            if marche == "spreads" and not 1.0 <= abs(pa) <= 3.0:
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
                best = meilleure_ligne(gs, mes_sites)
                if best is None:
                    continue
                if marche == "totals":
                    p_plus = sum(v for (a, b), v in dist.items() if a + b > pa)
                    p_mod, etq, txt = (p_plus if x == "Plus" else 1 - p_plus), "Total", f"{x} de {pa:g}"
                else:
                    pt = float(best["point"])
                    p_mod = sum(v for (a, b), v in dist.items() if ((a - b) if x == dom else (b - a)) + pt > 0)
                    etq, txt = "Puck line", f"{x} {pt:+g}"
                p_m = float(np.mean(pm[x]))
                if _pin and marche == "totals":
                    p_m = _opp.avec_pinnacle(p_m, _opp.proba_pinnacle(_pin, "totals", _nom_eq.get(dom, dom),
                                                                      _nom_eq.get(vis, vis), x == "Plus", pa))
                candidats.append({"Match": match, "Heure": heures.get(match, ""), "type": "équipe", "Marché": etq,
                                  "Sélection": txt, "point": float(best["point"]), "joueur": None,
                                  "marche_brut": marche, "sel_brut": x,
                                  "Cote": int(best["cote"]), "Book": best["book"], "p_marche": p_m,
                                  "p_bot": melanger(p_m, min(0.98, max(0.02, p_mod)),
                                                    equipes.poids_match("LNH", poids))})

import compare_props
for m in reps:
    for pr in m.props:
        if pr.flag or pr.over is None or not pr.games or not -300 <= int(pr.over) <= 500:   # +500 et plus : ligne douteuse
            continue
        io_ = cote_en_proba(pr.over)
        # un seul côté offert (ex. « 1 point ou plus ») : la marge du site y est plus grosse, ~8 % (19 déc. :
        # avec 4,5 %, ces props avaient un faux avantage d'environ 3 points et remplissaient les Top picks)
        p_un = io_ / (io_ + cote_en_proba(pr.under)) if pr.under is not None else io_ / 1.08
        # 22 déc. (3.3) : chances du marché = moyenne des sites, comme en NBA et en NFL (avant : un seul site)
        _cmp = compare_props.comparer(pr.sites, pr.book)
        if _cmp["n_sites"] < compare_props.MIN_SITES:
            continue                    # un seul avis : trop peu pour juger la cote
        p_m = _cmp["p_moyenne"]
        taux = [(w, h) for w, h in ((0.5, pr.hit_season), (0.3, pr.hit_l10), (0.2, pr.hit_l5)) if h is not None]
        p_hist = sum(w * h for w, h in taux) / sum(w for w, _ in taux)
        if pr.market in ("points_1plus", "points") and float(pr.line) == 0.5:
            _part = _parts_an.get(nhl.norm(pr.player))
            if _part is not None:              # 22 déc. : historique corrigé avec la part d'avantage numérique
                import an_lnh
                p_hist = an_lnh.p_corrigee(p_hist, _part)
        candidats.append({"Match": f"{m.away.abbrev} @ {m.home.abbrev}", "Heure": m.start_local, "type": "prop",
                          "Marché": pr.market, "Sélection": f"{pr.player} plus de {pr.line:g}", "point": pr.line,
                          "joueur": pr.player, "Cote": int(pr.over), "Book": pr.book, "p_marche": p_m,
                          "marche_brut": "prop", "sel_brut": None,
                          # même règle que les autres sports : 85 % marché, 15 % historique du joueur
                          "p_bot": melanger(p_m, min(p_m + 0.2, 0.95, max(p_m - 0.2, 0.05, p_hist)), poids),
                          # 22 déc. : notés pour comparer plus tard, aucun effet sur les paris
                          "p_un_site": p_un, "p_hist": p_hist, "sites": pr.sites, "site_ref": pr.book})
        # 22 déc. (3.4) : l'autre côté, « moins de », comme en NBA et en NFL. Seulement avec une ligne en .5 et au
        # moins 2 avis indépendants qui offrent les DEUX côtés (sinon la marge enlevée n'est qu'une supposition).
        _deux = compare_props.deux_cotes(pr.sites)
        _cmp2 = compare_props.comparer(_deux, pr.book)
        if _cmp2["n_sites"] < compare_props.MIN_SITES or float(pr.line) % 1 != 0.5:
            continue
        _under = compare_props.meilleur_moins(_deux)
        if not -300 <= _under["under"] <= 500:
            continue
        p_mm, h_m = 1 - _cmp2["p_moyenne"], 1 - p_hist
        candidats.append({**candidats[-1], "Sélection": f"{pr.player} moins de {pr.line:g}", "Cote": _under["under"],
                          "Book": _under["book"], "p_marche": p_mm, "p_un_site": 1 - p_un, "p_hist": h_m,
                          "p_bot": melanger(p_mm, min(p_mm + 0.2, 0.95, max(p_mm - 0.2, 0.05, h_m)), poids)})

cand = pd.DataFrame(candidats)
cand_moins = pd.DataFrame()
top = pd.DataFrame()
if not cand.empty:
    cand = cand[cand["Match"].isin(pas_commence)] if pas_commence else cand.iloc[0:0]
if not cand.empty:
    cand["Edge"] = cand["p_bot"] * cand["Cote"].apply(cote_en_decimal) - 1
    cand["edge_min"] = ui.seuils_edge(cand, np.where(cand["type"] == "prop", EDGE_MIN_PROP, EDGE_MIN_EQUIPE))
    cand["Cote min."] = [cote_min_us(p, e) for p, e in zip(cand["p_bot"], cand["edge_min"])]
    notes = []
    for _, r in cand.iterrows():
        n = "⚠️ edge trop beau, revérifier la cote" if r["Edge"] > EDGE_SUSPECT else ""
        if r["type"] == "équipe" and any(partant.get(e, (None, 0, "faible"))[2] not in ("élevée", "confirmé")
                                         for e in r["Match"].split(" @ ")):
            n = (n + " · gardien à confirmer").strip(" ·")
        fatigues_ = [e for e in r["Match"].split(" @ ") if e in fatigue]
        if fatigues_:
            n = (n + f" · {' et '.join(fatigues_)} a joué hier (fatigue comptée)").strip(" ·")
        notes.append(n)
    cand["Note"] = notes

    def cote_mon_site(r):
        if not mon_site:
            return None
        if r["marche_brut"] == "h2h" and not cotes.empty:
            d = cotes[(cotes["match"] == r["Match"]) & (cotes["equipe"] == r["sel_brut"]) & (cotes["book"] == mon_site)]
        elif r["marche_brut"] in ("totals", "spreads") and not tot.empty:
            d = tot[(tot["match"] == r["Match"]) & (tot["marche"] == r["marche_brut"]) & (tot["sel"] == r["sel_brut"])
                    & (tot["point"] == r["point"]) & (tot["book"] == mon_site)]
        elif r["marche_brut"] == "prop" and nhl.norm(str(r["Book"])) == nhl.norm(str(mon_site)):
            return r["Cote"]
        else:
            return None
        return None if d.empty else int(d["cote"].iloc[0])

    cand["Cote mon site"] = [cote_mon_site(r) for _, r in cand.iterrows()]
    # Vraie cote bet365 (OddsPapi) pour « gagnant du match », si la clé est là
    try:
        import oddspapi
        _b365 = oddspapi.gagnants(secret("ODDSPAPI_KEY"), "LNH", prochain=_prochain) if mon_site and "bet365" in str(mon_site).lower() else []
    except Exception:
        _b365 = []
    _lu365, _age365 = (oddspapi.lu_le(_b365), oddspapi.age_min(_b365)) if _b365 else (None, None)
    if _b365:
        _noms = {t.abbrev: t.name for m_ in reps for t in (m_.home, m_.away)}
        def _c365(r):
            # 1) la vraie cote bet365 (OddsPapi) ; 2) sinon, ce que PropLine donne ; 3) sinon, la cote estimée
            vis_, dom_ = (str(r["Match"]).split(" @ ") + ["", ""])[:2]
            n_dom, n_vis = _noms.get(dom_, dom_), _noms.get(vis_, vis_)
            c = None
            if r["marche_brut"] == "h2h":
                autre = vis_ if r["sel_brut"] == dom_ else dom_
                c = oddspapi.cote_bet365(_b365, _noms.get(r["sel_brut"], r["sel_brut"]), _noms.get(autre, ""))
            elif r["marche_brut"] == "totals":
                c = oddspapi.cote_total(_b365, n_dom, n_vis, str(r["sel_brut"]).startswith("Plus"), r["point"])
            elif r["marche_brut"] == "spreads":
                c = oddspapi.cote_ecart(_b365, n_dom, n_vis, r["sel_brut"] == dom_, r["point"])
            elif r["marche_brut"] == "prop":
                c = oddspapi.cote_prop(_b365, n_dom, n_vis, r.get("joueur"), r["Marché"],
                                        " moins de " not in str(r["Sélection"]), r["point"])
            return c if c is not None else r["Cote mon site"]
        cand["Cote mon site"] = [_c365(r) for _, r in cand.iterrows()]
    cand["Jouable"] = [jouable(c, m) for c, m in zip(cand["Cote mon site"], cand["Cote min."])]
    cand = ui.sur_mon_site(cand, mon_site)
    if not cand.empty:
        cand["lu_bet365"] = _lu365
        cand["Edge"] = cand["p_bot"] * cand["Cote"].apply(cote_en_decimal) - 1
        # cote bet365 seulement estimée : on exige 2 % de plus (20 déc.)
        cand["edge_min"] = ui.seuils_edge(cand, np.where(cand["type"] == "prop", EDGE_MIN_PROP, EDGE_MIN_EQUIPE))
        cand["Cote min."] = [cote_min_us(p, e) for p, e in zip(cand["p_bot"], cand["edge_min"])]
        cand["Note"] = [(("⚠️ edge trop beau, revérifier la cote" if e > EDGE_SUSPECT else "") + " · " +
                         str(n).replace("⚠️ edge trop beau, revérifier la cote", "")).strip(" ·")
                        for e, n in zip(cand["Edge"], cand["Note"])]
    else:
        cand = cand.assign(Edge=pd.Series(dtype=float))
    # 22 déc. : les « moins de » sont seulement NOTÉS (compare_props_lnh) tant qu'on n'a pas vu si bet365 les offre
    # vraiment : aucun effet sur les paris, les suivis ou les compteurs.
    if not compare_props.MOINS_ACTIF and not cand.empty:
        _est_moins = (cand["type"] == "prop") & cand["Sélection"].astype(str).str.contains(" moins de ", regex=False)
        cand_moins, cand = cand[_est_moins], cand[~_est_moins]
    # 24 déc. (accord de Jérémy) : props LNH, Pinnacle décide, avec le modèle à 0 % (voir juge.py). Les props de l'ancienne méthode
    # (moyenne des sites + 15 % d'historique) ne sont plus misées : elles restent en suivi, pour comparer.
    cand["juge"], cand["sans_marche"] = "", False
    cand["p_ancien"] = np.where(cand["type"] == "prop", cand["p_bot"], np.nan) if not cand.empty else None
    try:
        import bonnes
        import juge
        _abs_lnh = {nhl.norm(x.player) for m in reps for t in (m.away, m.home) for x in t.injuries
                    if not str(x.status).lower().startswith(("day", "quest"))}
        _av_lnh = bonnes.matchs_lnh([m for m in reps if f"{m.away.abbrev} @ {m.home.abbrev}" in pas_commence], aujourdhui.isoformat(), TZ)
        _connus_lnh = bonnes.noms_lnh(_pin, nhl.norm)
        _pp = juge.props_lnh(_b365, _pin, _av_lnh, _connus_lnh, _abs_lnh, nhl.norm, heures, datetime.now(TZ))
    except Exception as err:                 # sans Pinnacle, aucune prop misée ; le reste de la page continue
        print(f"[juge LNH] {type(err).__name__} : {err}", flush=True)
        _pp, _av_lnh = [], pd.DataFrame()
    if _pp:
        _pp = pd.DataFrame(_pp)
        _pp["edge_min"] = 0.03
        _pp["Cote min."] = [cote_min_us(p, 0.03) for p in _pp["p_bot"]]
        _pp["Jouable"] = [jouable(c, mn) for c, mn in zip(_pp["Cote"], _pp["Cote min."])]
        cand = pd.concat([cand, _pp], ignore_index=True)
    # Match où le bot n'a pas trouvé de gardien (site LNH surchargé) : analyse incomplète, pas de pick
    sans_gardien = {abbr for abbr, (nom_, _, _) in partant.items() if not nom_}
    incomplet = cand["Match"].apply(lambda mt: any(e in sans_gardien for e in str(mt).split(" @ "))).astype(bool)
    if sans_gardien:
        st.warning(f"⚠️ Gardien introuvable pour {', '.join(sorted(sans_gardien))} (site de la LNH surchargé). "
                   "Pas de pick sur ces matchs. Réessaie dans quelques minutes avec « Mettre à jour » dans Réglages.")
    # 20 déc. : un pari pris n'est plus jamais retiré. Donc un pari de MATCH attend que les deux gardiens
    # soient confirmés (Daily Faceoff, souvent après l'entraînement du matin), sauf à 90 min ou moins du match.
    def _attend_gardiens(mt):
        eqs = str(mt).split(" @ ")
        if all(str(partant.get(e, (None, 0, ""))[2]) == "confirmé" for e in eqs):
            return False
        try:
            hh, mm = map(int, str(heures.get(mt, "")).split(":")[:2])
            _now = datetime.now(TZ)
            return (_now.replace(hour=hh, minute=mm, second=0) - _now).total_seconds() > 90 * 60
        except (ValueError, TypeError):
            return False
    attente = (cand["type"] == "équipe") & cand["Match"].map(_attend_gardiens).astype(bool) if not cand.empty \
        else pd.Series(dtype=bool)
    _vieille = ui.cote_perimee(cand, _age365) if not cand.empty else pd.Series(False, index=cand.index)
    if not cand.empty:
        attente = attente | _vieille       # vieille cote bet365 : jamais de mise
    sans_juge = (cand["type"] == "prop") & cand["juge"].ne("pinnacle")
    cand["_sans_juge"] = sans_juge
    cand.loc[sans_juge, "Note"] = ["pas de mise : ancienne méthode, Pinnacle décide maintenant" + (" · " + str(n) if n else "") for n in cand.loc[sans_juge, "Note"]]
    cand["_edge_ancien"] = pd.to_numeric(cand["p_ancien"], errors="coerce") * cand["Cote"].astype(float).apply(cote_en_decimal) - 1
    cand["_ancienne_bon"] = (sans_juge & (cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["_edge_ancien"] >= cand["edge_min"])
                             & (cand["_edge_ancien"] <= EDGE_SUSPECT) & ~incomplet & ~attente)
    ok = cand[(cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["Edge"] >= cand["edge_min"])
              & (cand["Edge"] <= EDGE_SUSPECT) & ~incomplet & ~attente & ~sans_juge]   # « trop beau » = probablement une erreur
    # 25 déc. : les paris de match sont suivis, jamais misés ; sans mise, pas besoin d'attendre les gardiens
    ok = ui.separer_matchs(cand, ok, cand[(cand["Cote"] >= COTE_MIN_US) & (cand["Cote"] <= COTE_MAX_US) & (cand["Edge"] >= cand["edge_min"])
                                          & (cand["Edge"] <= EDGE_SUSPECT) & ~incomplet & ~_vieille])
    top = ok.sort_values("Edge", ascending=False).drop_duplicates("joueur").head(NB_PICKS)
    top = ui.appliquer_pause(top, "LNH")

# 1er janv. : quatre onglets. Tout le reste est dans « Plus » et continue de rouler (le robot note la même chose qu'avant).
_t_paris, tab_resultats, tab_blesses, _t_plus = st.tabs(["Paris", "Résultats", "Blessés", "Plus"])
with _t_paris:
    tab_top, _z_suivis = st.container(), st.container()
with _t_plus:
    tab_gardiens, tab_matchs, tab_bankroll, tab_suivis, tab_bonnes, tab_paris, tab_props, tab_journal = st.tabs(
        ["🥅 Gardiens", "📋 Matchs", "Bankroll", "👀 Tous les suivis", "🎯 Bonnes chances", "Cotes des matchs", "Props", "Journal"])

with tab_matchs:
    _ent = {}
    for _b in (globals().get("buts_prevus") or []):
        _v = lambda x: f"{x:.1f}".replace(".", ",")
        _ent[_b["Match"]] = (f"🥅 Buts prévus : {_v(_b['buts_vis'])} – {_v(_b['buts_dom'])} · total {_v(_b['Total prévu'])}"
                             f" · gardiens {_b['Gardiens (vis. / dom.)']}")
    ui.onglet_matchs(cand, top, _ent, heures, gh_lire, gh_ecrire, "matchs_lnh.csv", aujourdhui.isoformat())

COLS_TOP = ["Heure", "Match", "Marché", "Sélection", "Cote", "Book", "Cote mon site", "Jouable",
            "p_marche", "p_bot", "Edge", "Cote min.", "Note"]
FMT_TOP = {"p_marche": "{:.1%}", "p_bot": "{:.1%}", "Edge": "{:+.1%}"}

with tab_top:
    st.markdown("#### 🤖 Paris du bot")
    ui.bandeau("Le bot montre seulement les paris où il voit un avantage. "
               "Vert ✅ = joue-le · Rouge ❌ = passe ton tour. Vérifie les gardiens avant de miser.")
    if cand.empty:
        ui.cartes_differees(pd.DataFrame(), mon_site, "Heure", "🏒")   # paris déjà pris par le robot
        ui.vide("Aucun pari disponible", "Pas de cotes, ou les matchs ont commencé.")
    elif top.empty:
        ui.cartes_differees(top, mon_site, "Heure", "🏒")   # tes picks encore en jeu, s'il y en a
        ui.vide("Aucun nouveau pari", "Aucun pari ne passe les règles en ce moment.")
    else:
        ui.cartes_differees(top, mon_site, "Heure", "🏒")
        st.caption("Cote min. = la pire cote acceptable. Vérifie que les gardiens sont confirmés avant de miser.")
    ui.heure_analyse(TZ)

ui.etape("LNH bankroll")
with tab_bankroll:
    bk, sha_bk = gh_lire("bankroll_lnh.csv")
    if bk.empty:
        bk = pd.DataFrame(columns=["date", "match", "type", "marche", "selection", "point", "joueur",
                                   "cote", "mise", "statut", "gain"])
    bk = bk.astype({"gain": float, "mise": float, "statut": str, "selection": str, "match": str})
    bk["date"] = bk["date"].astype(str)
    change = False
    # 19 déc. : les props « 1 point ou plus » de ce soir venaient d'un bug (marge sous-estimée).
    # On les sort du nouveau départ (gardées dans les archives, rien d'effacé). Fait une seule fois.
    if "modele" in bk and len(bk):
        _bug = (bk["date"] == "2026-12-19") & bk["marche"].astype(str).isin(["points_1plus", "player_points_1plus"]) \
            & (bk["modele"].astype(str) == ui.MODELE) & ~bk["statut"].astype(str).str.startswith("Suivi")
        if _bug.any():
            bk.loc[_bug, "modele"] = "bug-19-dec"
            bk.loc[_bug, "note"] = "sorti des stats : choisi à cause du bug de marge du 19 déc."
            change = True
    # Nouvelle analyse : les picks d'aujourd'hui dont le match n'a pas commencé sont refaits
    def _lignes(df_):
        return [{"date": aujourdhui.isoformat(), "match": r["Match"], "type": r["type"], "marche": r["Marché"],
                 "selection": r["Sélection"], "point": r["point"], "joueur": r["joueur"], "cote": r["Cote"],
                 "mise": ui.unites_de(r) * ui.VALEUR_UNITE, "statut": "En attente", "gain": 0.0,
                 **ui.champs_suivi(r)}
                for _, r in df_.iterrows()] if df_ is not None and not df_.empty else []
    nouveaux = _lignes(top.sort_values("Edge", ascending=False) if len(top) else top)   # meilleurs d'abord
    _modif = lambda r: str(r["date"]) == aujourdhui.isoformat() and r["match"] in pas_commence
    # Sans cotes (PropLine en panne), on ne retire RIEN : ce n'est pas le bot qui a changé d'avis
    if (pas_commence or nouveaux) and not (cotes.empty and tot.empty):
        bk, change = ui.remplacer_picks(bk, nouveaux, _modif, fichier="bankroll_lnh.csv",
                                        maintien=ui.a_maintenir(cand, EDGE_MIN_EQUIPE))
    if not cand.empty:
        cand["_exclu"] = (incomplet | attente | sans_juge).reindex(cand.index, fill_value=False).astype(bool)
    ui.noter_analyse("LNH", cand, top, gh_lire, gh_ecrire)       # 22 déc. : lignes regardées à ce passage
    _anciens = cand[cand["sans_marche"].ne(True)] if "sans_marche" in cand else cand      # sans les lignes que seul Pinnacle donne
    try:                            # 22 déc. : note 1 site (ancienne méthode) et moyenne des sites (props LNH)
        compare_props.noter(pd.concat([_anciens, cand_moins]) if len(cand_moins) else _anciens, aujourdhui.isoformat(), gh_lire, gh_ecrire)
    except Exception as err:
        print(f"[compare props] pas noté : {err}", flush=True)
    _aur = ui.auraient_ete_mises(cand, top, COTE_MIN_US, COTE_MAX_US, EDGE_SUSPECT)
    _mat = ui.matchs_suivis(cand)                    # 25 déc. : paris de match, en suivi seulement
    _anc = equipes.anciens_picks(cand, top)          # 24 déc. : ce que l'ancienne méthode aurait misé, en suivi seulement
    _juges = cand[~cand["_sans_juge"]] if "_sans_juge" in cand else cand
    bk, _ch = ui.ajouter_suivis(bk, _lignes(ui.paris_proches(_juges, pd.concat([top, _aur, _anc, _mat]), EDGE_SUSPECT)), _modif,
                                auraient=_lignes(_aur), anciennes=_lignes(_anc), matchs=_lignes(_mat))
    change = change or _ch
    bk, _ch = ui.noter_fermeture(bk, _anciens, _modif)      # 22 déc. : chances du marché avant le match (CLV)
    change = change or _ch
    for d in sorted(set(bk.loc[bk["statut"].isin(["En attente", "Suivi"]), "date"].astype(str))):
        jeux = {f"{g['awayTeam']['abbrev']} @ {g['homeTeam']['abbrev']}": g
                for g in (get_json(f"{NHL}/score/{d}") or {}).get("games", [])
                if g.get("gameState") in ("FINAL", "OFF")}
        boxes = {}
        for i, r in bk[(bk["date"].astype(str) == d) & bk["statut"].isin(["En attente", "Suivi"])].iterrows():
            g = jeux.get(r["match"])
            if not g:
                continue
            if r["type"] == "prop" and g["id"] not in boxes:
                boxes[g["id"]] = get_json(f"{NHL}/gamecenter/{g['id']}/boxscore")
            st_, gn_ = regler(r, g, boxes.get(g["id"]))
            bk.at[i, "statut"], bk.at[i, "gain"] = ui.statut_regle(r["statut"], st_), gn_
            change = True
    if secret("GITHUB_TOKEN") is None:
        st.warning("Bankroll non sauvegardée : ajoute GITHUB_TOKEN et GITHUB_REPO dans les Secrets.")
    elif change:
        gh_ecrire("bankroll_lnh.csv", bk, sha_bk)
    ui.afficher_cartes_differees(bk, cand)
    bk = ui.depuis_v2(bk)          # nouveau départ à 1000 $ : seulement le modèle corrigé (le fichier garde tout)

    regles_ = bk[bk["statut"].isin(["Gagné", "Perdu", "Remboursé", "Annulé"])]
    hier = (aujourdhui - timedelta(days=1)).isoformat()
    il_y_a_7 = (aujourdhui - timedelta(days=7)).isoformat()
    h = regles_[regles_["date"].astype(str) == hier]
    s7 = regles_[regles_["date"].astype(str) >= il_y_a_7]
    fiche = lambda df: f"{(df['statut'] == 'Gagné').sum()}-{(df['statut'] == 'Perdu').sum()}"
    gain = lambda df: df["gain"].astype(float).sum() if len(df) else 0.0
    mise7 = s7["mise"].astype(float).sum() if len(s7) else 0.0
    couleur = lambda x: ui.VERT if x > 0 else ui.ROUGE if x < 0 else None
    ui.stats([("Solde fictif", f"{BANKROLL_DEPART + gain(regles_):,.0f} $", couleur(gain(regles_))),
              ("Hier", f"{fiche(h)} · {gain(h):+.0f} $", couleur(gain(h))),
              ("ROI 7 jours", f"{gain(s7) / mise7:+.1%}" if mise7 else "—", couleur(gain(s7)))])
    _clair = lambda df: df.assign(selection=[ui.texte_pari(m_, s_) for m_, s_ in zip(df["marche"], df["selection"])])
    attente = _clair(bk[bk["statut"] == "En attente"])
    st.markdown(f"**En attente ({len(attente)})**")
    if len(attente):
        st.dataframe(attente[[c_ for c_ in ["date", "match", "marche", "selection", "cote", "mise", "note"] if c_ in attente]],
                         hide_index=True, width="stretch")
    if len(regles_):
        st.markdown("**Historique**")
        st.dataframe(_clair(regles_).sort_values("date", ascending=False)[["date", "match", "selection", "cote", "statut", "gain"]],
                     hide_index=True, width="stretch")

with tab_paris:
    if globals().get("buts_prevus"):
        st.markdown("**🥅 Buts prévus par le modèle**")
        _bp = pd.DataFrame(buts_prevus)
        _vue = pd.DataFrame({"Heure": _bp["Heure"], "Match": _bp["Match"],
                             "Buts (vis. – dom.)": [f"{v:.1f} – {d:.1f}" for v, d in zip(_bp["buts_vis"], _bp["buts_dom"])],
                             "Total prévu": _bp["Total prévu"], "Plus de 5.5": _bp["Plus de 5.5"],
                             "Plus de 6.5": _bp["Plus de 6.5"], "Gardiens (vis. / dom.)": _bp["Gardiens (vis. / dom.)"]})
        st.dataframe(_vue.style.format({"Total prévu": "{:.1f}", "Plus de 5.5": "{:.0%}", "Plus de 6.5": "{:.0%}"}),
                     hide_index=True, width="stretch")
        st.caption("Modèle seul (stats, buts attendus MoneyPuck, gardiens, fatigue), pour information : "
                   "le bot ne mise pas sur les paris de match.")
    if not paris:
        st.info("Pas encore de cotes pour les matchs d'aujourd'hui (ou les matchs ont commencé).")
    else:
        df = pd.DataFrame(paris).sort_values("Valeur espérée", ascending=False)
        st.caption("100 % marché : ton modèle ne compte plus dans les paris de match. Le bot les suit, sans miser.")
        st.dataframe(
            df.style.format({"Marché": "{:.1%}", "Bot": "{:.1%}", "Écart": "{:+.1%}", "Valeur espérée": "{:+.1%}"})
              .map(lambda v: "color: #1a7f37; font-weight: 600" if isinstance(v, float) and v > 0 else "",
                   subset=["Écart", "Valeur espérée"]),
            hide_index=True, width="stretch")

with tab_resultats:
    ui.page_resultats(ui.sans_suivis(bk), "🏒", secret("GITHUB_TOKEN") is not None, BANKROLL_DEPART)

with _z_suivis:
    simple.cartes_suivis(bk, "LNH")
with tab_suivis:
    ui.page_suivis(bk, "🏒")

with tab_bonnes:                       # 24 déc. : onglet « 🎯 Bonnes chances » (rien n'est misé ici)
    try:                               # un onglet à part : il ne doit jamais faire planter le reste de la page
        import bonnes
        import parallele
        _bc, _sha_bc = gh_lire(bonnes.FICHIERS["LNH"])
        _bc, _ch_bc = bonnes.regler_lnh(
            _bc, lambda j: {f"{g['awayTeam']['abbrev']} @ {g['homeTeam']['abbrev']}": g["id"]
                            for g in (get_json(f"{NHL}/score/{j}") or {}).get("games", []) if g.get("gameState") in ("FINAL", "OFF")},
            lambda gid: get_json(f"{NHL}/gamecenter/{gid}/boxscore"))
        if not parallele.lecture_seule() and _pin and globals().get("_b365"):
            _bc, _aj = bonnes.ajouter(_bc, bonnes.candidats(_b365, _pin, _av_lnh, _connus_lnh, _abs_lnh, nhl, datetime.now(TZ), "LNH"))
            _ch_bc = _ch_bc or _aj
        if _ch_bc and secret("GITHUB_TOKEN") is not None:
            gh_ecrire(bonnes.FICHIERS["LNH"], _bc, _sha_bc)
        bonnes.page(_bc, aujourdhui.isoformat(), "LNH")
    except Exception as err:
        print(f"[bonnes chances] LNH {type(err).__name__} : {err}", flush=True)
        st.warning("L'onglet « Bonnes chances » a rencontré une erreur. Fais une capture et envoie-la à Claude.")

with tab_gardiens:
    _lu = getattr(globals().get("dfo"), "LU_A", {}).get(aujourdhui.isoformat())
    if n_conf:
        st.caption(f"✅ {n_conf} gardiens confirmés par Daily Faceoff"
                   f"{f' (page lue à {_lu})' if _lu else ''}. Les autres : estimation du bot "
                   "(derniers départs). Daily Faceoff est revérifié aux 10 minutes.")
    else:
        st.caption("Aucun gardien confirmé pour l'instant (Daily Faceoff ne les a pas encore annoncés, "
                   "ou sa page n'a pas répondu). Estimation du bot d'après les derniers départs.")
    for m in reps:
        st.markdown(f"**{m.away.abbrev} @ {m.home.abbrev}** · {m.start_local}")
        for t in (m.away, m.home):
            icone = "✅" if t.goalie_confidence == "confirmé" else "❔"
            st.write(f"{icone} {t.abbrev} : {t.probable_goalie or '?'} — {t.goalie_confidence} ({t.goalie_note})")
    st.divider()
    st.caption("Meilleurs gardiens (buts sauvés par match vs la moyenne)")
    top = (pd.DataFrame([{"Gardien": noms.get(g, g), "Effet": round(e, 2),
                          "Départs": int((departs["gardien"] == g).sum())} for g, e in effets.items()])
             .sort_values("Effet", ascending=False).head(15))
    st.dataframe(top, hide_index=True, width="stretch")

with tab_blesses:
    bl = pd.DataFrame([{"Équipe": t.abbrev, "Joueur": i.player, "Pos": i.position, "Statut": i.status,
                        "Blessure": i.injury, "Retour": i.return_date}
                       for m in reps for t in (m.away, m.home) for i in t.injuries])
    if bl.empty:
        st.info("Aucun blessé signalé pour les équipes qui jouent.")
    else:
        st.dataframe(bl, hide_index=True, width="stretch")

with tab_props:
    if not avec_props:
        st.info("Active « Player props » en haut pour les afficher.")
    else:
        pr = pd.DataFrame([{"Match": f"{m.away.abbrev} @ {m.home.abbrev}", "Joueur": p.player, "Marché": p.market,
                            "Ligne": p.line, "Over": p.over, "Under": p.under, "Moy. L10": p.avg_l10, "L5": p.hit_l5,
                            "L10": p.hit_l10, "Saison": p.hit_season, "Note": p.flag}
                           for m in reps for p in m.props])
        if pr.empty:
            st.info("Aucune prop disponible pour l'instant.")
        else:
            st.dataframe(pr.sort_values("L10", ascending=False)
                           .style.format({"L5": "{:.0%}", "L10": "{:.0%}", "Saison": "{:.0%}"}, na_rep="-"),
                         hide_index=True, width="stretch")
        if restantes:
            st.caption(f"Requêtes PropLine restantes : {restantes}")

with tab_journal:
    journal, sha = journal_lire()
    if secret("GITHUB_TOKEN") is None:
        st.warning("Journal non configuré : ajoute GITHUB_TOKEN et GITHUB_REPO dans les Secrets pour le garder.")
    elif lignes_journal:
        journal = pd.concat([journal, pd.DataFrame(lignes_journal)], ignore_index=True)
        journal = journal.drop_duplicates(["date", "match"], keep="last")
        if journal_ecrire(journal, sha):
            st.success(f"Journal mis à jour : {len(lignes_journal)} match(s) d'aujourd'hui enregistrés.")
    if not journal.empty:
        resultats = {(r["date"], r["dom"], r["vis"]): int(r["marge"] > 0) for _, r in saison.iterrows()}
        journal["victoire_dom"] = [resultats.get((d, h, v)) for d, h, v in zip(journal["date"], journal["dom"], journal["vis"])]
        joues = journal.dropna(subset=["victoire_dom"])
        st.metric("Matchs joués dans le journal", f"{len(joues)} / {MIN_MATCHS_TEST}")
        if len(joues) >= MIN_MATCHS_TEST:
            y = joues["victoire_dom"].astype(int).values
            essais = pd.DataFrame([{"Poids modèle": round(w, 1),
                                    "Log-loss": log_loss([melanger(a, b, w) for a, b in
                                                          zip(joues["p_marche_dom"], joues["p_modele_dom"])], y)}
                                   for w in np.arange(0, 1.01, 0.1)])
            best = essais.loc[essais["Log-loss"].idxmin()]
            st.write(f"Meilleur poids pour ton modèle : **{best['Poids modèle']}** (plus bas = mieux)")
            st.dataframe(essais.style.format({"Log-loss": "{:.4f}"}), hide_index=True, width="stretch")
            if best["Poids modèle"] == 0:
                st.warning("Le marché seul fait mieux : ton modèle n'ajoute rien par-dessus les cotes pour l'instant.")
        st.download_button("Télécharger le journal (CSV)", journal.to_csv(index=False), "journal_paris_lnh.csv")

simple.noter(gh_lire, gh_ecrire, get_json, NHL, datetime.now(TZ), "LNH")      # complète le Top 3 s'il en manque
ui.etape(None)
