"""Surveillance NBA (27 déc., demande de Jérémy). Programme SÉPARÉ du robot : il ne mise jamais, ne touche ni aux bankrolls ni aux règles.

Il reste allumé l'après-midi et le soir (.github/workflows/surveille.yml) et regarde :
1. les lignes des joueurs sur les autres sites (PropLine), environ aux 5 minutes. Signal : au moins 3 sites stables et indépendants
   bougent la même ligne dans le même sens en 20 minutes ;
2. le rapport officiel des blessés de la NBA (un PDF aux 15 minutes) ;
3. la liste des blessés d'ESPN, en plan B.
Quand ça bouge : une alerte sur le cellulaire (ntfy) et une ligne dans alertes_nba.csv (branche « donnees »), avec le temps que Bet99
a pris pour suivre. Aucune requête OddsPapi. Les clés viennent des secrets et ne sont jamais affichées.
Usage : python surveille.py DOSSIER_DONNEES [--essai]     (--essai : une seule lecture de chaque source, aucune alerte, rien d'écrit)
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from statistics import NormalDist, median
from zoneinfo import ZoneInfo

import ecarts

ET = ZoneInfo("America/Toronto")
PROPLINE = "https://api.prop-line.com/v1/sports/basketball_nba"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
NBA_PDF = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{:%Y-%m-%d_%I_%M%p}.pdf"
NTFY_DEFAUT = "jeremy-bot-f83b45cf6a2f"
STATS = {"player_points": "points", "player_rebounds": "rebonds", "player_assists": "passes", "player_threes": "tirs de 3"}
F_ALERTES, F_ETAT = "alertes_nba.csv", "surveille_etat.json"
COLS = ["jour", "heure", "type", "match", "debut", "joueur", "stat", "sens", "ligne_avant", "ligne_apres", "mouvement", "n_sites", "sites",
        "cause", "source_cause", "heure_cause", "bet99_ligne", "bet99_cote", "bet99_en_retard", "bet99_suit_min", "bet365_ligne",
        "bet365_lu_a", "envoyee"]

HEURE_DEBUT = 11               # heure de l'Est
DUREE_MAX = 5.4 * 3600         # GitHub coupe à 6 h : on s'arrête avant et on se relance
LECTURE_MIN = 5 * 60           # au mieux une lecture des lignes aux 5 minutes
PLAFOND_JOUR = 250             # requêtes PropLine de la surveillance par jour (sur 1000, partagées avec le robot)
RESERVE_ROBOT = 400            # s'il en reste moins que ça, la surveillance arrête : le robot passe avant
PHOTOS_MAX = 45 * 60           # on ne compare jamais avec des lignes plus vieilles
FENETRE = 20 * 60              # un mouvement se mesure sur les 20 dernières minutes
SEUIL = 0.25                   # en écarts-types : 50 % qui devient environ 60 %, ou 2 points sur une ligne de 18.5. Choix de départ, à juger
MIN_SITES = 3                  # sites stables et indépendants qui bougent ensemble
PART_SITES = 0.6               # et au moins 60 % des sites stables qui ont cette ligne
MINUTES_IMPORTANT = 26.0       # un joueur « important » joue au moins 26 minutes en moyenne (10 derniers matchs)
ALERTES_MAX = 12               # par jour
SUIVI_BET99 = 60 * 60          # on regarde pendant 1 h si Bet99 suit
CAUSE_MAX = 60 * 60            # une nouvelle de moins d'une heure peut expliquer un mouvement

FAUX = ("prizepicks", "underdog", "sleeper", "dabble", "pick6", "parlayplay", "thrillzz", "fliff", "sportzino", "rebet")
# Mesuré sur nos cotes LNH des 22, 26 et 27 déc. : ces sites bougent souvent seuls, puis reviennent. Ils ne confirment jamais un signal.
BRUYANTS = {"fanatics", "sevenbet", "prophetx", "kalshi", "smarkets", "polymarket", "polymarketus"}
# Mêmes cotes = un seul avis. Vérifié sur nos données LNH (Bally, betPARX, Unibet, Elabet, Jazz, Courtside) ou écrit dans la documentation
# de PropLine (LowVig, Onyx et les copies officielles). Les noms sont ceux de PropLine, sans espaces ni « _ ».
COPIES = {"unibet": "ballybet", "betparx": "ballybet", "elabet": "bet99", "jazzsports": "heritage", "heritagesports": "heritage",
          "courtside": "draftkings", "onyx": "draftkings", "dkpredictions": "draftkings", "lowvig": "betonlineag",
          "sportsbettingag": "betonlineag", "7bet": "sevenbet"}
CIBLES = {"bet99", "bet365"}   # là où Jérémy a un compte : ce sont elles qu'on veut attraper en retard
N01 = NormalDist()


# ---------------------------------------------------------------- petites fonctions

def lettres(s) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower() if c.isalnum())


def cle_joueur(nom) -> str:
    s = unicodedata.normalize("NFKD", str(nom or "")).encode("ascii", "ignore").decode().lower().replace("-", " ")
    m = [w for w in re.sub(r"[^a-z0-9 ]", "", s).split() if w not in ("jr", "sr", "ii", "iii", "iv")]
    return " ".join(m)


def groupe(site) -> str:
    n = lettres(site)
    return COPIES.get(n, n)


def dec(c) -> float:
    c = float(c)
    return 1 + 100 / -c if c < 0 else 1 + c / 100


def heure(x) -> datetime:
    return datetime.fromisoformat(str(x).replace("Z", "+00:00"))


def hhmm(t: datetime) -> str:
    return f"{t.astimezone(ET):%H:%M}"


def ecart_type(stat: str, ligne: float) -> float:
    """Ordre de grandeur de la variation d'un joueur d'un match à l'autre. Sert à comparer 18.5 à 1.90 avec 21.5 à 1.87."""
    a, b = {"player_points": (0.30, 2.5), "player_rebounds": (0.35, 1.2), "player_assists": (0.35, 1.0)}.get(stat, (0.45, 0.7))
    return a * float(ligne) + b


# ---------------------------------------------------------------- lignes des sites

def retiree(o: dict, mk: dict) -> bool:
    """Le site a enlevé cette ligne : PropLine la garde, mais « last_seen_at » arrête d'avancer. On ne parie pas sur une ligne disparue."""
    vu, maj = o.get("last_seen_at"), mk.get("last_update")
    if not vu or not maj:
        return False
    try:
        return (heure(maj) - heure(vu)).total_seconds() > 60
    except (TypeError, ValueError):
        return False


def lire_lignes(evts: list[dict]) -> dict:
    """{(id du match, stat, clé du joueur): {"nom", "sites": {groupe: {"ligne", "plus", "moins", "centre"}}}}.
    Pour chaque site : la ligne la plus proche de 50 %, avec les deux côtés. « centre » : la valeur que le site attend du joueur."""
    brut: dict = {}
    for e in evts or []:
        for bk in e.get("bookmakers") or []:
            n = lettres(bk.get("key") or bk.get("title"))
            if n == "betr" or any(x in n for x in FAUX):
                continue
            for mk in bk.get("markets") or []:
                if mk.get("key") not in STATS:
                    continue
                for o in mk.get("outcomes") or []:
                    if retiree(o, mk):
                        continue
                    j, px, pt, cote = o.get("description"), o.get("price"), o.get("point"), str(o.get("name", "")).lower()
                    if not j or px in (None, 0) or pt is None or cote not in ("over", "under"):
                        continue
                    k = (str(e.get("id")), mk["key"], cle_joueur(j))
                    d = brut.setdefault(k, {"nom": j, "l": {}})
                    d["l"].setdefault((groupe(n), n), {}).setdefault(float(pt), {})[cote] = float(px)
    out = {}
    for k, d in brut.items():
        sites = {}
        for (g, n), lignes in d["l"].items():
            choix = None
            for pt, c in lignes.items():
                if len(c) < 2:
                    continue
                a, b = 1 / dec(c["over"]), 1 / dec(c["under"])
                p = min(0.97, max(0.03, a / (a + b)))
                if choix is None or abs(p - 0.5) < abs(choix[1] - 0.5):
                    choix = (pt, p, c)
            # un site et ses copies = un seul avis ; l'original passe avant la copie
            if choix and (g not in sites or n == g):
                pt, p, c = choix
                sites[g] = {"ligne": pt, "plus": c["over"], "moins": c["under"], "centre": pt + ecart_type(k[1], pt) * N01.inv_cdf(p)}
        if sites:
            out[k] = {"nom": d["nom"], "sites": sites}
    return out


def mouvements(photos: list[tuple[float, dict]], maintenant: float) -> list[dict]:
    """Compare la dernière photo des lignes à la plus vieille des 20 dernières minutes."""
    if len(photos) < 2:
        return []
    recentes = [l for t, l in photos[:-1] if maintenant - t <= FENETRE]
    avant, apres = recentes[0] if recentes else photos[-2][1], photos[-1][1]      # lectures espacées (budget) : la précédente
    out = []
    for k, neuf in apres.items():
        vieux = avant.get(k)
        if not vieux:
            continue
        ecarts = {}
        for g, s in neuf["sites"].items():
            v = vieux["sites"].get(g)
            if v:
                ecarts[g] = (s["centre"] - v["centre"]) / ecart_type(k[1], v["ligne"])
        stables = {g: x for g, x in ecarts.items() if g not in BRUYANTS and g not in CIBLES}
        for sens in (1, -1):
            oui = [g for g, x in stables.items() if x * sens >= SEUIL]
            if len(oui) >= MIN_SITES and len(oui) >= PART_SITES * len(stables):
                mv = median(stables[g] for g in oui)
                out.append({"cle": k, "nom": neuf["nom"], "sens": sens, "mouvement": mv, "sites": sorted(oui),
                            "ligne_avant": median(vieux["sites"][g]["ligne"] for g in oui),
                            "ligne_apres": median(neuf["sites"][g]["ligne"] for g in oui),
                            "centre_avant": median(vieux["sites"][g]["centre"] for g in oui),
                            "centre": median(neuf["sites"][g]["centre"] for g in oui), "cibles": {
                                c: {**neuf["sites"][c], "en_retard": ecarts.get(c, 0.0) * sens < 0.4 * abs(mv)}
                                for c in CIBLES if c in neuf["sites"]}})
    return sorted(out, key=lambda m: -abs(m["mouvement"]))


# ---------------------------------------------------------------- nouvelles

STATUTS = ("out", "doubtful", "questionable", "probable", "available")


def lire_rapport(texte: str, connus: dict, jour) -> dict:
    """Texte du PDF officiel -> {clé du joueur: statut} pour les matchs du jour. On cherche chaque joueur connu sous la forme
    « Nom, Prénom Statut », espaces enlevés : ça marche même si le PDF colle les mots."""
    t = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9,/]", "", t)
    morceaux = re.split(r"(\d{2}/\d{2}/20\d{2})", t)
    veut = f"{jour:%m/%d/%Y}"
    corps = "".join(b for a, b in zip(morceaux[1::2], morceaux[2::2]) if a == veut)
    trouves = {}
    for nom in {i["nom"] for i in connus.values()}:
        p = unicodedata.normalize("NFKD", nom).encode("ascii", "ignore").decode().lower().split()
        if len(p) < 2:
            continue
        m = re.search(re.sub(r"[^a-z0-9]", "", "".join(p[1:])) + "," + re.sub(r"[^a-z0-9]", "", p[0]) + "(" + "|".join(STATUTS) + ")", corps)
        if m:
            trouves[cle_joueur(nom)] = m.group(1)
    return trouves


def lire_espn(data: dict) -> dict:
    out = {}
    for t in (data or {}).get("injuries") or []:
        for i in t.get("injuries") or []:
            n = (i.get("athlete") or {}).get("displayName")
            if n:
                out[cle_joueur(n)] = str(i.get("status") or "").lower()
    return out


def joueurs_connus(lignes: list[dict]) -> dict:
    """Feuilles de match -> {clé: {nom, equipe (la dernière), min, pts}} (moyennes des 10 derniers matchs)."""
    par: dict = {}
    for r in lignes:
        par.setdefault(cle_joueur(r.get("joueur")), []).append(r)

    def moy(l, c):
        v = [float(x[c]) for x in l if x.get(c) not in (None, "")]
        return sum(v) / len(v) if v else 0.0
    return {k: {"nom": l[-1]["joueur"], "equipe": l[-1]["equipe"], "min": moy(l[-10:], "MIN"), "pts": moy(l[-10:], "PTS")} for k, l in par.items() if k}


# ---------------------------------------------------------------- textes

def nb(x) -> str:
    return f"{float(x):g}"


def texte_mouvements(l: list[dict]) -> str:
    t = [f"▶ {l[0]['match']} · {l[0]['debut']}", f"Pourquoi : {next((a['cause'] for a in l if a['cause']), 'pas encore connu')}"]
    for a in l[:4]:
        t += ["", f"{a['joueur']} · {a['sens']} de {nb(a['ligne_avant'])} {STATS.get(a['stat'], a['stat'])}",
              f"Ailleurs : {nb(a['ligne_avant'])} → {nb(a['ligne_apres'])} ({a['n_sites']} sites)"]
        if a["bet99_ligne"] != "":
            t.append(f"Bet99 : {nb(a['bet99_ligne'])} à {float(a['bet99_cote']):.2f} " + ("👈 pas encore bougé" if a["bet99_en_retard"] else "(a déjà bougé)"))
        t.append(f"bet365 : {nb(a['bet365_ligne'])} à {a['bet365_lu_a']}, à vérifier" if a["bet365_ligne"] != "" else "bet365 : à vérifier")
    if len(l) > 4:
        t += ["", f"Et {len(l) - 4} autres lignes de ce match."]
    return "\n".join(t + ["", "Test, pas un pari du bot. Si la ligne a déjà bougé, laisse passer."])


def texte_absence(a: dict) -> str:
    return "\n".join([f"▶ {a['match']} · {a['debut']}", f"{a['cause']}", f"À regarder, s'ils n'ont pas bougé : {a['sites']}" if a["sites"] else
                      "Regarde les lignes de ses coéquipiers.", "Le robot surveille leurs lignes. Test, pas un pari du bot."])


# ---------------------------------------------------------------- la surveillance

class Surveillance:
    def __init__(self, dossier: str, cle: str, http, envoyer, publier, horloge=time.time, dormir=time.sleep, essai=False):
        self.dossier, self.cle, self.http, self.envoyer, self.publier = dossier, cle, http, envoyer, publier
        self.horloge, self.dormir, self.essai = horloge, dormir, essai
        self.photos: list = []
        self.evts: list = []
        self.evts_lus = 0.0
        self.bloc = True
        self.restantes = None
        self.prochaine_lecture = 0.0
        self.pdf_lu = None
        self.absents: dict = {}            # clé -> {statut, source, heure}
        self.vus: dict = {}                # source -> derniers absents lus (la première lecture sert de point de départ, sans alerte)
        self.dispos: set = set()           # confirmés présents par le rapport officiel : ESPN, souvent en retard, ne compte plus pour eux
        self.nouvelles: list = []
        self.suivis: list = []
        self.dernier_signe = 0.0
        self.connus = joueurs_connus(self.csv("cache_joueurs_nba.csv"))
        self.alertes = self.csv(F_ALERTES)
        self.etat = self._etat()
        self.brut: list = []               # dernière réponse complète de PropLine, pour le test « meilleur site »
        self.carnet = self.sans_risque(lambda: ecarts.Carnet(dossier))
        self.journal = self.sans_risque(lambda: ecarts.Journal(dossier))
        self.sans_risque(lambda: self.carnet.regler(self.csv("cache_saison_nba.csv"), self.csv("cache_joueurs_nba.csv")))

    @staticmethod
    def sans_risque(f):
        """Le test « meilleur site » (31 déc.) ne doit jamais empêcher une alerte : une erreur y est notée, puis on continue."""
        try:
            return f()
        except Exception as err:
            print(f"[ecarts] {type(err).__name__}", flush=True)
            return None

    def noter_ecarts(self) -> int:
        ok = {str(e["id"]): (self.nom_match(e), heure(e["commence_time"]), str(e.get("home_team", ""))) for e in self.matchs()}
        self.sans_risque(lambda: self.journal.noter(self.brut, ok, self.maintenant(), sys.modules[__name__]))
        n = self.carnet.noter(self.brut, ok, self.maintenant(), sys.modules[__name__])
        print(f"[ecarts] {n} en ce moment", flush=True)
        return n

    # -- fichiers
    def csv(self, f) -> list[dict]:
        p = os.path.join(self.dossier, f)
        if not os.path.exists(p):
            return []
        with open(p, encoding="utf-8", newline="") as fh:
            return list(csv.DictReader(fh))

    def _etat(self) -> dict:
        try:
            with open(os.path.join(self.dossier, F_ETAT), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def maintenant(self) -> datetime:
        return datetime.fromtimestamp(self.horloge(), timezone.utc)

    def jour(self) -> str:
        return self.maintenant().astimezone(ET).date().isoformat()

    def utilisees(self) -> int:
        """Requêtes PropLine de la surveillance depuis minuit UTC (19 h au Québec), gardées d'un relais à l'autre."""
        j = self.maintenant().date().isoformat()
        if self.etat.get("jour_utc") != j:
            self.etat.update(jour_utc=j, requetes=0)
            self.restantes = None
        return int(self.etat.get("requetes") or 0)

    def sauver(self, message: str) -> None:
        if self.essai:
            return
        self.etat.update(dernier_signe=self.maintenant().astimezone(ET).isoformat(timespec="minutes"), propline_restantes=self.restantes)
        with open(os.path.join(self.dossier, F_ETAT), "w", encoding="utf-8") as fh:
            json.dump(self.etat, fh, ensure_ascii=False, indent=1)
        fichiers = [F_ETAT]
        if self.alertes:
            with open(os.path.join(self.dossier, F_ALERTES), "w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, COLS, extrasaction="ignore")
                w.writeheader()
                w.writerows(self.alertes)
            fichiers.append(F_ALERTES)
        if self.sans_risque(self.carnet.sauver if self.carnet else lambda: False):
            fichiers.append(ecarts.FICHIER)
        if self.sans_risque(self.journal.sauver if self.journal else lambda: False):
            fichiers.append(ecarts.JOURNAL)
        self.publier(fichiers, message)
        self.dernier_signe = self.horloge()

    # -- PropLine
    def propline(self, chemin: str, **params):
        """Une requête, si le budget le permet. Le texte des erreurs n'est jamais affiché : l'adresse contient la clé."""
        if self.utilisees() >= PLAFOND_JOUR or (self.restantes is not None and self.restantes < RESERVE_ROBOT):
            return None
        self.etat["requetes"] = self.utilisees() + 1
        code, data, entetes = self.http(f"{PROPLINE}/{chemin}", {**params, "apiKey": self.cle})
        for h in ("x-requests-remaining", "x-ratelimit-remaining"):
            v = {str(a).lower(): b for a, b in (entetes or {}).items()}.get(h)
            try:
                self.restantes = int(float(v))
                break
            except (TypeError, ValueError):
                continue
        if code != 200:
            print(f"[propline] {chemin.split('?')[0]} : réponse {code}", flush=True)
            return None
        return data

    def matchs(self) -> list[dict]:
        """Matchs du jour pas encore commencés."""
        t = self.maintenant()
        if not self.evts or self.horloge() - self.evts_lus > 3 * 3600:
            d = self.propline("events")
            if isinstance(d, list):
                self.evts, self.evts_lus = [e for e in d if isinstance(e, dict) and e.get("commence_time")], self.horloge()
        return [e for e in self.evts if heure(e["commence_time"]) > t and heure(e["commence_time"]).astimezone(ET).date().isoformat() == self.jour()]

    def lire(self) -> dict | None:
        auj = self.matchs()
        if not auj:
            return None
        ids = {str(e["id"]) for e in auj}
        p = {"markets": ",".join(STATS), "oddsFormat": "american"}
        data = None
        if self.bloc:
            data = self.propline("odds", **p)
            if data is not None and (not isinstance(data, list) or not any(isinstance(e, dict) and str(e.get("id")) in ids and e.get("bookmakers") for e in data)):
                self.bloc, data = False, None
                print("[propline] pas de lecture en bloc : un match à la fois", flush=True)
        if data is None and not self.bloc:
            data = [d for d in (self.propline(f"events/{i}/odds", **p) for i in sorted(ids)) if isinstance(d, dict)]
        if not data:
            return None
        self.brut = [e for e in data if isinstance(e, dict) and str(e.get("id")) in ids]
        return lire_lignes(self.brut)

    def intervalle(self) -> float:
        """Assez espacé pour que le budget dure jusqu'au dernier match (ou jusqu'à 19 h, quand il revient)."""
        t = self.maintenant()
        auj = self.matchs()
        if not auj:
            return 15 * 60
        minuit = datetime.combine(t.date() + timedelta(days=1), datetime.min.time(), timezone.utc)
        fin = min(max(heure(e["commence_time"]) for e in auj), minuit)
        cout = 1 if self.bloc else len(auj)
        reste = PLAFOND_JOUR - self.utilisees()
        if self.restantes is not None:
            reste = min(reste, self.restantes - RESERVE_ROBOT)
        if reste < cout:
            return max(60.0, (minuit - t).total_seconds() + 30)
        return max(LECTURE_MIN, (fin - t).total_seconds() * cout / reste)

    # -- nouvelles
    def noter_statuts(self, statuts: dict, source: str) -> None:
        t = self.maintenant()
        avant = self.vus.get(source)
        absents = {k for k, x in statuts.items() if x in ("out", "doubtful") or "injured reserve" in x}
        self.vus[source] = absents
        for k in absents:
            if source == "NBA":
                self.dispos.discard(k)
            if k in self.absents or k in self.dispos or (avant is not None and k in avant):
                continue
            self.absents[k] = {"statut": statuts[k], "source": source, "heure": t}
            if avant is not None:
                self.nouvelles.append({"joueur": k, "statut": statuts[k], "source": source, "heure": t, "vue": False})
        if source != "NBA":
            return
        for k in [k for k, x in statuts.items() if x == "available"]:
            self.dispos.add(k)
            if self.absents.pop(k, None) and avant is not None:
                self.nouvelles.append({"joueur": k, "statut": "de retour", "source": source, "heure": t, "vue": True})

    def lire_nouvelles(self) -> None:
        t = self.maintenant().astimezone(ET)
        case = t.replace(minute=t.minute // 15 * 15, second=0, microsecond=0)
        for recul in range(1 if self.pdf_lu else 6):
            c = case - timedelta(minutes=15 * recul)
            if self.pdf_lu and c <= self.pdf_lu:
                break
            code, corps, _ = self.http(NBA_PDF.format(c), None, brut=True)
            if code == 200 and corps:
                try:
                    import pypdf
                    texte = "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(io.BytesIO(corps)).pages)
                    st = lire_rapport(texte, self.connus, t.date())
                except Exception as err:
                    print(f"[nba] rapport illisible : {type(err).__name__}", flush=True)
                    break
                self.pdf_lu = c
                self.n_rapport = len(st)
                self.noter_statuts(st, "NBA")
                break
        code, data, _ = self.http(ESPN, None)
        if code == 200 and isinstance(data, dict):
            self.n_espn = len(lire_espn(data))
            self.noter_statuts(lire_espn(data), "ESPN")

    # -- alertes
    def match_de(self, id_match) -> dict | None:
        return next((e for e in self.evts if str(e["id"]) == str(id_match)), None)

    def match_du_joueur(self, cle_j) -> dict | None:
        """Le match à venir de ce joueur : celui où ses coéquipiers ont des lignes."""
        i = self.connus.get(cle_j)
        if not i or not self.photos:
            return None
        n: dict = {}
        for (m, _, j) in self.photos[-1][1]:
            if j != cle_j and self.connus.get(j, {}).get("equipe") == i["equipe"]:
                n[m] = n.get(m, 0) + 1
        ids = {str(e["id"]) for e in self.matchs()}
        n = {m: x for m, x in n.items() if m in ids and x >= 3}
        return self.match_de(max(n, key=n.get)) if n else None

    def bet365_connue(self, cle_j, stat) -> tuple:
        """Dernière ligne bet365 lue par le robot aujourd'hui (aucune requête de plus)."""
        l = [r for r in self.csv(f"compare_props_nba_{self.jour()}.csv") if r.get("stat") == stat and cle_joueur(r.get("joueur")) == cle_j and r.get("bet365_plus")]
        if not l:
            return "", ""
        r = min(l, key=lambda x: abs(1 / dec(x["bet365_plus"]) - 0.52))
        return float(r["ligne"]), r["heure"]

    def nom_match(self, e) -> str:
        return f"{str(e.get('away_team', '')).split()[-1]} @ {str(e.get('home_team', '')).split()[-1]}"

    def ajouter(self, l: list[dict], titre: str, texte: str) -> None:
        """Une seule alerte sur le cellulaire pour tout ce qui bouge dans un match, mais une ligne par joueur dans le fichier."""
        envoyees = {(x["heure"], x["match"], x["type"]) for x in self.alertes if x["jour"] == l[0]["jour"] and x["envoyee"] == "oui"}
        ok = not self.essai and len(envoyees) < ALERTES_MAX and self.envoyer(titre, texte)
        for a in l:
            self.alertes.append({**{c: "" for c in COLS}, **a, "envoyee": "oui" if ok else "non"})
        print(f"[alerte] {titre} | envoyée : {'oui' if ok else 'non'}", flush=True)

    def cause_de(self, m: dict) -> dict | None:
        """La nouvelle la plus récente (1 h) sur un joueur important de la même équipe."""
        t, eq = self.maintenant(), self.connus.get(m["cle"][2], {}).get("equipe")
        l = [n for n in self.nouvelles if (t - n["heure"]).total_seconds() <= CAUSE_MAX and n["joueur"] != m["cle"][2]
             and eq and self.connus.get(n["joueur"], {}).get("equipe") == eq and self.connus[n["joueur"]]["min"] >= MINUTES_IMPORTANT / 2]
        return max(l, key=lambda n: (self.connus[n["joueur"]]["min"], n["heure"])) if l else None

    def verifier_mouvements(self) -> int:
        par_match: dict = {}
        deja = {(x["jour"], x["match"], x["joueur"], x["stat"], x["sens"]) for x in self.alertes if x["type"] == "mouvement"}
        for m in mouvements(self.photos, self.horloge()):
            e = self.match_de(m["cle"][0])
            i = self.connus.get(m["cle"][2], {})
            if not e or heure(e["commence_time"]) <= self.maintenant() or i.get("min", 0) < MINUTES_IMPORTANT / 2:
                continue
            sens = "plus" if m["sens"] > 0 else "moins"
            k = (self.jour(), self.nom_match(e), m["nom"], m["cle"][1], sens)
            if k in deja:
                continue
            deja.add(k)
            c = self.cause_de(m)
            b9, (l365, h365) = m["cibles"].get("bet99"), self.bet365_connue(m["cle"][2], m["cle"][1])
            a = {"jour": k[0], "heure": hhmm(self.maintenant()), "type": "mouvement", "match": k[1], "debut": hhmm(heure(e["commence_time"])),
                 "joueur": m["nom"], "stat": k[3], "sens": sens, "ligne_avant": m["ligne_avant"], "ligne_apres": m["ligne_apres"],
                 "mouvement": round(m["mouvement"], 2), "n_sites": len(m["sites"]), "sites": " ".join(m["sites"]),
                 "cause": f"{self.connus[c['joueur']]['nom']} {'est de retour' if c['statut'] == 'de retour' else 'absent'}" if c else "",
                 "source_cause": c["source"] if c else "", "heure_cause": hhmm(c["heure"]) if c else "",
                 "bet99_ligne": b9["ligne"] if b9 else "", "bet99_cote": round(dec(b9[sens]), 2) if b9 else "",
                 "bet99_en_retard": "oui" if b9 and b9["en_retard"] else "", "bet365_ligne": l365, "bet365_lu_a": h365}
            par_match.setdefault(k[1], []).append((a, m, b9))
        for l in par_match.values():
            i0 = len(self.alertes)
            noms = list(dict.fromkeys(a["joueur"] for a, _, _ in l))
            titre = f"🚨 {noms[0]}{f' et {len(noms) - 1} autre' + ('s' if len(noms) > 2 else '') if len(noms) > 1 else ''} : ça bouge (test)"
            self.ajouter([a for a, _, _ in l], titre, texte_mouvements([a for a, _, _ in l]))
            for n, (_, m, b9) in enumerate(l):
                if b9 and b9["en_retard"]:
                    self.suivis.append({"i": i0 + n, "cle": m["cle"], "sens": m["sens"], "but": (m["centre_avant"] + m["centre"]) / 2,
                                        "debut": self.horloge()})
        return sum(len(l) for l in par_match.values())

    def suivre_bet99(self) -> int:
        """Combien de minutes Bet99 a pris pour faire au moins la moitié du chemin (« + de 60 » s'il n'a pas suivi)."""
        n = 0
        for s in list(self.suivis):
            b = (self.photos[-1][1].get(s["cle"]) or {"sites": {}})["sites"].get("bet99")
            age = self.horloge() - s["debut"]
            if b and (b["centre"] - s["but"]) * s["sens"] >= 0:
                self.alertes[s["i"]]["bet99_suit_min"] = str(round(age / 60))
            elif age >= SUIVI_BET99:
                self.alertes[s["i"]]["bet99_suit_min"] = "plus de 60"
            else:
                continue
            self.suivis.remove(s)
            n += 1
        return n

    def verifier_absences(self) -> int:
        n = 0
        for x in [x for x in self.nouvelles if not x["vue"]]:
            x["vue"] = True
            i = self.connus.get(x["joueur"])
            if not i or i["min"] < MINUTES_IMPORTANT:
                continue
            e = self.match_du_joueur(x["joueur"])
            if not e or any(a["jour"] == self.jour() and a["type"] == "absence" and cle_joueur(a["joueur"]) == x["joueur"] for a in self.alertes):
                continue
            co = sorted(((self.connus[j]["pts"], d["nom"], median(s["ligne"] for s in d["sites"].values())) for (mid, st, j), d in self.photos[-1][1].items()
                         if mid == str(e["id"]) and st == "player_points" and j != x["joueur"] and j not in self.absents
                         and self.connus.get(j, {}).get("equipe") == i["equipe"]), reverse=True)[:3]
            mot = "absent" if x["statut"] != "doubtful" else "très incertain"
            a = {"jour": self.jour(), "heure": hhmm(self.maintenant()), "type": "absence", "match": self.nom_match(e), "debut": hhmm(heure(e["commence_time"])),
                 "joueur": i["nom"], "cause": f"{i['nom']} : {mot} ({x['source']}, {hhmm(x['heure'])})", "source_cause": x["source"],
                 "heure_cause": hhmm(x["heure"]), "sites": ", ".join(f"{nom} plus de {nb(l)} points" for _, nom, l in co)}
            self.ajouter([a], f"🏥 {i['nom']} {mot} (test)", texte_absence(a))
            n += 1
        return n

    # -- la boucle
    def tour(self) -> None:
        self.lire_nouvelles()
        urgence = any(not x["vue"] and self.connus.get(x["joueur"], {}).get("min", 0) >= MINUTES_IMPORTANT for x in self.nouvelles)
        neuf = 0
        if self.horloge() >= self.prochaine_lecture or (urgence and self.photos and self.horloge() - self.photos[-1][0] >= 90):
            l = self.lire()
            if l:
                self.photos = [(t, x) for t, x in self.photos if self.horloge() - t <= PHOTOS_MAX] + [(self.horloge(), l)]
                self.sans_risque(self.noter_ecarts)
                neuf += self.verifier_mouvements() + self.suivre_bet99()
            self.prochaine_lecture = self.horloge() + self.intervalle()
        if self.photos:
            neuf += self.verifier_absences()
        if neuf:
            self.sauver(f"Alertes NBA {hhmm(self.maintenant())}")
        elif self.horloge() - self.dernier_signe >= 3600:
            self.sauver(f"Surveillance NBA {hhmm(self.maintenant())}")

    def marcher(self) -> bool:
        """Vrai s'il reste des matchs : un relais doit prendre la suite."""
        debut = self.horloge()
        erreurs = 0
        while self.horloge() - debut < DUREE_MAX:
            if self.maintenant().astimezone(ET).hour < HEURE_DEBUT:
                if self.maintenant().astimezone(ET).hour < HEURE_DEBUT - 1:
                    print("Trop tôt : rien à surveiller", flush=True)
                    return False
                self.dormir(60)
                continue
            t0 = self.horloge()
            try:
                if not self.matchs() and self.evts:
                    print("Plus aucun match à venir aujourd'hui", flush=True)
                    self.sauver("Surveillance NBA terminée")
                    return False
                self.tour()
                erreurs = 0
            except Exception as err:               # une erreur ne doit pas tout arrêter ; le type seulement, jamais l'adresse avec la clé
                erreurs += 1
                print(f"[erreur] {type(err).__name__} ({erreurs})", flush=True)
                if erreurs >= 10:
                    raise SystemExit("10 erreurs de suite") from None
            self.dormir(max(5.0, 60 - (self.horloge() - t0)))
        self.sauver("Surveillance NBA : relais")
        return True


# ---------------------------------------------------------------- le vrai monde

def http(url, params=None, brut=False):
    import requests
    try:
        r = requests.get(url, params=params, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        if brut:
            return r.status_code, r.content if r.content[:4] == b"%PDF" else None, r.headers
        return r.status_code, r.json() if r.status_code == 200 else None, r.headers
    except (requests.RequestException, ValueError) as err:
        return type(err).__name__, None, {}


def envoyer(titre: str, texte: str) -> bool:
    import requests
    try:
        r = requests.post(f"https://ntfy.sh/{os.environ.get('NTFY_SUJET') or NTFY_DEFAUT}", data=texte.encode("utf-8"), timeout=10,
                          params={"title": titre, "priority": "high"})
        return r.status_code == 200
    except requests.RequestException:
        return False


def publier_dans(dossier):
    def git(*a):
        return subprocess.run(["git", "-C", dossier, *a], capture_output=True, text=True)

    def publier(fichiers, message):
        git("add", *fichiers)
        if git("diff", "--cached", "--quiet").returncode == 0:
            return
        git("commit", "-q", "-m", message)
        for _ in range(5):
            if git("pull", "-q", "--rebase", "origin", "donnees").returncode == 0 and git("push", "-q", "origin", "HEAD:donnees").returncode == 0:
                return
            git("rebase", "--abort")
            time.sleep(5)
        print("[git] pas publié, on réessaiera à la prochaine sauvegarde", flush=True)
    return publier


def essai(s: Surveillance) -> int:
    """Lit chaque source une fois, pour de vrai. Aucune alerte, rien d'écrit."""
    s.n_rapport = s.n_espn = 0
    s.lire_nouvelles()
    print(f"joueurs connus : {len(s.connus)}")
    print(f"rapport NBA : {hhmm(s.pdf_lu) if s.pdf_lu else 'PAS LU'}, {s.n_rapport} joueurs reconnus")
    print(f"ESPN : {s.n_espn} blessés")
    d = s.propline("events")
    s.evts, s.evts_lus = [e for e in d or [] if isinstance(e, dict) and e.get("commence_time")], s.horloge()
    print(f"PropLine : {len(s.evts)} matchs annoncés, requêtes restantes : {s.restantes}")
    a_venir = sorted((e for e in s.evts if heure(e["commence_time"]) > s.maintenant()), key=lambda e: e["commence_time"])
    n = 0
    if a_venir:                                     # le soir, les matchs du jour sont finis : on lit ceux du prochain jour
        jour = heure(a_venir[0]["commence_time"]).astimezone(ET).date().isoformat()
        s.jour = lambda: jour
        l = s.lire() or {}
        n = len(l)
        sites: dict = {}
        for d in l.values():
            for g in d["sites"]:
                sites[g] = sites.get(g, 0) + 1
        print(f"lignes du {jour} : {n}, en bloc : {'oui' if s.bloc else 'non'}, coût total de l'essai : {s.utilisees()} requêtes, restantes : {s.restantes}")
        print("sites :", ", ".join(f"{g} {x}" for g, x in sorted(sites.items(), key=lambda k: -k[1])))
        print("à prendre pour un signal :", ", ".join(sorted(g for g in sites if g not in BRUYANTS and g not in CIBLES)) or "aucun")
        print("joueurs reconnus :", sum(k[2] in s.connus for k in l), "sur", n)
        tab = ecarts.tableau(s.brut, sys.modules[__name__])
        for v in ecarts.VOULUS:
            com = sum(1 for d in tab.values() for si in d["lignes"].values() if v in si and ecarts.juste(si.get("pinnacle")) is not None)
            print(f"{v} : {sum(1 for d in tab.values() for si in d['lignes'].values() if v in si)} lignes, dont {com} comparables à Pinnacle")
        for (_, st, _, li, se, si), v in sorted(ecarts.ecarts(tab, sys.modules[__name__]).items(), key=lambda x: -x[1]["edge"])[:15]:
            print(f"  écart : {v['nom']} {se} de {nb(li)} {STATS[st]} | {si} {v['cote']:.2f} | juste {100 * v['p']:.1f} % | +{100 * v['edge']:.1f} % | {v['n_autres']} autres sites")
    return 0 if s.pdf_lu and s.n_espn and s.evts else 1


if __name__ == "__main__":
    cle_ = os.environ.get("PROPLINE_API_KEY", "").strip()
    if not cle_:
        sys.exit("Secret PROPLINE_API_KEY absent")
    dossier_ = next((a for a in sys.argv[1:] if not a.startswith("--")), "donnees")
    s_ = Surveillance(dossier_, cle_, http, envoyer, publier_dans(dossier_), essai="--essai" in sys.argv)
    if s_.essai:
        sys.exit(essai(s_))
    relais = s_.marcher()
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh_:
            fh_.write(f"relais={'oui' if relais else 'non'}\n")
