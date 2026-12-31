"""Test « meilleur site » (31 déc., accord de Jérémy) : Bet99 et Mise-o-jeu paient-ils parfois plus que la valeur juste de Pinnacle ?

Branché sur la surveillance NBA : même lecture PropLine, AUCUNE requête de plus. Ne mise jamais, n'envoie aucune alerte, ne touche ni aux
bankrolls ni aux règles. Écrit seulement ecarts_sites.csv (une ligne par pari et par site)
et pinnacle_propline_nba.csv (branche « donnees »).
Un écart : cote du site x chances justes de Pinnacle - 1 >= 3 %, à la MÊME ligne, cote de 1.75 à 3.50. Il compte seulement s'il est
encore là à la lecture suivante (« confirme_a ») : la cote gardée pour le bilan est celle de cette deuxième lecture, pas la première.
"""
from __future__ import annotations

import csv
import os
from datetime import datetime
from statistics import median
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/Toronto")
FICHIER = "ecarts_sites.csv"
JOURNAL = "pinnacle_propline_nba.csv"
VOULUS = ("bet99", "miseojeu")
EDGE_MIN, COTE_MIN, COTE_MAX = 0.03, 1.75, 3.50
EDGE_LOUCHE = 0.12             # au-dessus : probablement une erreur de cote. Noté à part (« louche »), jamais mélangé au bilan
AVIS_MIN = 3                   # sites indépendants (sans Pinnacle ni le site visé) pour dire que le marché est d'accord
BOITE = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST", "player_threes": "3PT"}
COLS = ["jour", "match", "debut", "domicile", "joueur", "stat", "ligne", "sens", "site", "vu_a", "cote_vue", "edge_vu", "confirme_a", "cote", "p_juste", "edge",
        "p_autres", "n_autres", "louche", "fini_a", "minutes", "retours", "p_fin", "edge_fin", "resultat", "gain"]


def tableau(evts: list[dict], outils) -> dict:
    """{(match, stat, clé du joueur): {"nom", "lignes": {ligne: {site: {"over": cote, "under": cote}}}}}, toutes les lignes de tous les sites."""
    out: dict = {}
    for e in evts or []:
        for bk in e.get("bookmakers") or []:
            n = outils.lettres(bk.get("key") or bk.get("title"))
            if n == "betr" or any(x in n for x in outils.FAUX):
                continue
            for mk in bk.get("markets") or []:
                if mk.get("key") not in BOITE:
                    continue
                for o in mk.get("outcomes") or []:
                    j, px, pt, sens = o.get("description"), o.get("price"), o.get("point"), str(o.get("name", "")).lower()
                    if not j or px in (None, 0) or pt is None or sens not in ("over", "under") or outils.retiree(o, mk):
                        continue
                    d = out.setdefault((str(e.get("id")), mk["key"], outils.cle_joueur(j)), {"nom": j, "lignes": {}})
                    d["lignes"].setdefault(float(pt), {}).setdefault(n, {})[sens] = outils.dec(px)
    return out


def juste(c: dict | None) -> float | None:
    """Chances du « plus de » sans la marge du site ; il faut les deux côtés."""
    if not c or "over" not in c or "under" not in c:
        return None
    a, b = 1 / c["over"], 1 / c["under"]
    return a / (a + b)


def ecarts(tab: dict, outils) -> dict:
    """{(match, stat, joueur, ligne, sens, site): {"nom", "cote", "p", "edge", "p_autres", "n_autres"}} pour la lecture en cours."""
    out = {}
    for (m, stat, j), d in tab.items():
        for ligne, sites in d["lignes"].items():
            if float(ligne) == int(ligne):          # ligne entière : mise remise possible, le calcul ne vaut plus
                continue
            p = juste(sites.get("pinnacle"))
            if p is None:
                continue
            for site in VOULUS:
                c = sites.get(site) or {}
                autres: dict = {}
                for n, x in sites.items():
                    g, q = outils.groupe(n), juste(x)
                    if q is not None and n != "pinnacle" and g != outils.groupe(site) and g not in outils.BRUYANTS:
                        autres[g] = q
                for cote_, sens, pj in (("over", "plus", p), ("under", "moins", 1 - p)):
                    if cote_ not in c or not COTE_MIN <= c[cote_] <= COTE_MAX or c[cote_] * pj - 1 < EDGE_MIN:
                        continue
                    med = median(autres.values()) if autres else None
                    out[(m, stat, j, ligne, sens, site)] = {
                        "nom": d["nom"], "cote": c[cote_], "p": pj, "edge": c[cote_] * pj - 1, "n_autres": len(autres),
                        "p_autres": None if med is None else med if sens == "plus" else 1 - med}
    return out


class Carnet:
    """Le carnet du jour, gardé dans le fichier d'un relais à l'autre."""

    def __init__(self, dossier: str):
        self.chemin = os.path.join(dossier, FICHIER)
        self.lignes: list[dict] = []
        if os.path.exists(self.chemin):
            with open(self.chemin, encoding="utf-8", newline="") as fh:
                self.lignes = [{c: r.get(c, "") for c in COLS} for r in csv.DictReader(fh)]

    @staticmethod
    def cle(r: dict, outils) -> tuple:
        return r["match"], r["debut"], r["stat"], outils.cle_joueur(r["joueur"]), float(r["ligne"]), r["sens"], r["site"]

    def noter(self, evts: list[dict], matchs: dict, t: datetime, outils) -> int:
        """matchs : {id: (nom, début, équipe à domicile)} des matchs pas encore commencés. Rend le nombre d'écarts en cours."""
        tab, h = tableau(evts, outils), t.astimezone(ET).isoformat(timespec="seconds")
        vus = {k: v for k, v in ecarts(tab, outils).items() if k[0] in matchs}
        connus = {self.cle(r, outils): r for r in self.lignes}
        presents = set()
        for (m, stat, j, ligne, sens, site), v in vus.items():
            nom, debut, dom = matchs[m]
            deb = debut.astimezone(ET).isoformat(timespec="minutes")
            k = (nom, deb, stat, j, ligne, sens, site)
            presents.add(k)
            r = connus.get(k)
            if r is None:
                r = {c: "" for c in COLS} | {"jour": debut.astimezone(ET).date().isoformat(), "match": nom, "debut": deb, "domicile": dom, "joueur": v["nom"], "stat": stat,
                     "ligne": ligne, "sens": sens, "site": site, "vu_a": h, "cote_vue": round(v["cote"], 3), "edge_vu": round(v["edge"], 4), "retours": 0}
                self.lignes.append(r)
                connus[k] = r
            elif not r["confirme_a"] and not r["fini_a"]:
                r.update(confirme_a=h, cote=round(v["cote"], 3), p_juste=round(v["p"], 4), edge=round(v["edge"], 4), n_autres=v["n_autres"],
                         p_autres="" if v["p_autres"] is None else round(v["p_autres"], 4), louche="oui" if v["edge"] > EDGE_LOUCHE else "")
            elif r["fini_a"] and not r.get("_la"):
                r["retours"] = int(r["retours"] or 0) + 1
                if not r["confirme_a"]:              # parti avant d'être confirmé, puis revenu : on recommence à zéro
                    r.update(vu_a=h, cote_vue=round(v["cote"], 3), edge_vu=round(v["edge"], 4), fini_a="", minutes="")
            r["_la"] = True
        ids = {(n, d.astimezone(ET).isoformat(timespec="minutes")): m for m, (n, d, _) in matchs.items()}
        for k, r in connus.items():
            m = ids.get((k[0], k[1]))
            if m is None:
                if not r["fini_a"] and datetime.fromisoformat(r["debut"]) <= t:      # encore là au début du match
                    r["fini_a"] = r["debut"]
                    r["minutes"] = max(0, round((datetime.fromisoformat(r["debut"]) - datetime.fromisoformat(r["vu_a"])).total_seconds() / 60))
                continue
            p = juste(((tab.get((m, k[2], k[3])) or {"lignes": {}})["lignes"].get(k[4]) or {}).get("pinnacle"))
            if p is not None:                        # dernière valeur juste de Pinnacle avant le match, à la même ligne
                p = p if k[5] == "plus" else 1 - p
                r["p_fin"] = round(p, 4)
                if r["cote"] not in ("", None):
                    r["edge_fin"] = round(float(r["cote"]) * p - 1, 4)
            if k not in presents:
                r["_la"] = False
                if not r["fini_a"]:
                    r["fini_a"] = h
                    r["minutes"] = round((datetime.fromisoformat(h) - datetime.fromisoformat(r["vu_a"])).total_seconds() / 60)
        return len(presents)

    def regler(self, saison: list[dict], joueurs: list[dict]) -> int:
        """Gagné, perdu ou annulé (joueur qui n'a pas joué), avec les feuilles de match que le robot a déjà téléchargées. 1 $ par pari."""
        fin = {(datetime.fromisoformat(str(s["debut"])).astimezone(ET).date().isoformat(), str(s["nom_dom"]).split()[-1].lower()): str(s["id"])
               for s in saison if s.get("etat") == "post" and s.get("nom_dom")}
        from surveille import cle_joueur
        feuilles: dict = {}
        for x in joueurs:
            feuilles.setdefault(str(x["match_id"]), {})[cle_joueur(x["joueur"])] = x
        n = 0
        for r in self.lignes:
            if r["resultat"] or not r["cote"]:
                continue
            f = feuilles.get(fin.get((r["jour"], str(r["domicile"]).split()[-1].lower()), ""))
            if not f:
                continue
            x = f.get(cle_joueur(r["joueur"]))
            if not x or float(x.get("MIN") or 0) <= 0:
                r.update(resultat="Annulé", gain=0)
            else:
                v = float(x[BOITE[r["stat"]]])
                ok = v > float(r["ligne"]) if r["sens"] == "plus" else v < float(r["ligne"])
                r.update(resultat="Gagné" if ok else "Perdu", gain=round(float(r["cote"]) - 1, 3) if ok else -1)
            n += 1
        return n

    def sauver(self) -> bool:
        if not self.lignes:
            return False
        with open(self.chemin, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, COLS, extrasaction="ignore")
            w.writeheader()
            w.writerows(self.lignes)
        return True


class Journal:
    """31 déc. : cotes de Pinnacle vues chez PropLine, une ligne à chaque changement. Sert à vérifier si elles sont pareilles à celles
    d'OddsPapi (une lecture coûterait alors 1 requête au lieu de 2). Aucune requête de plus ; rien ne s'en sert pour parier."""
    COLS = ["jour", "heure", "match", "joueur", "stat", "ligne", "plus", "moins"]
    JOURS = 21

    def __init__(self, dossier: str):
        self.chemin = os.path.join(dossier, JOURNAL)
        self.lignes: list[dict] = []
        if os.path.exists(self.chemin):
            with open(self.chemin, encoding="utf-8", newline="") as fh:
                self.lignes = [{c: r.get(c, "") for c in self.COLS} for r in csv.DictReader(fh)]
        self.dernier = {self._cle(r): (str(r["plus"]), str(r["moins"])) for r in self.lignes}

    @staticmethod
    def _cle(r: dict) -> tuple:
        return r["jour"], r["match"], r["joueur"], r["stat"], str(float(r["ligne"]))

    def noter(self, evts: list[dict], matchs: dict, t: datetime, outils) -> int:
        n, h = 0, t.astimezone(ET)
        for (m, stat, _), d in tableau(evts, outils).items():
            if m not in matchs:
                continue
            for ligne, sites in d["lignes"].items():
                c = sites.get("pinnacle") or {}
                if "over" not in c or "under" not in c:
                    continue
                r = {"jour": matchs[m][1].astimezone(ET).date().isoformat(), "heure": f"{h:%H:%M}", "match": matchs[m][0], "joueur": d["nom"], "stat": stat,
                     "ligne": ligne, "plus": round(c["over"], 3), "moins": round(c["under"], 3)}
                prix = (str(r["plus"]), str(r["moins"]))
                if self.dernier.get(self._cle(r)) != prix:
                    self.dernier[self._cle(r)] = prix
                    self.lignes.append(r)
                    n += 1
        return n

    def sauver(self) -> bool:
        if not self.lignes:
            return False
        garder = set(sorted({r["jour"] for r in self.lignes})[-self.JOURS:])
        self.lignes = [r for r in self.lignes if r["jour"] in garder]
        with open(self.chemin, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, self.COLS, extrasaction="ignore")
            w.writeheader()
            w.writerows(self.lignes)
        return True


def bilan(lignes: list[dict]) -> str:
    """Résumé pour décider : par site, seulement les écarts confirmés et pas louches."""
    out = []
    for site in VOULUS:
        tous = [r for r in lignes if r["site"] == site]
        l = [r for r in tous if r["confirme_a"] and r["louche"] != "oui"]
        jours = len({r["jour"] for r in l}) or 1
        regles = [r for r in l if r["resultat"] in ("Gagné", "Perdu")]
        g = sum(float(r["gain"]) for r in regles)
        clv = [float(r["edge_fin"]) for r in l if r["edge_fin"] not in ("", None)]
        dur = [float(r["minutes"]) for r in l if r["minutes"] not in ("", None)]
        out.append(f"{site} : {len(tous)} vus, {len(l)} confirmés ({len(l) / jours:.1f} par jour), durée médiane {median(dur):.0f} min" if dur else
                   f"{site} : {len(tous)} vus, {len(l)} confirmés ({len(l) / jours:.1f} par jour)")
        if clv:
            out[-1] += f", avantage moyen juste avant le match {100 * sum(clv) / len(clv):+.1f} %"
        if regles:
            out[-1] += f", {sum(r['resultat'] == 'Gagné' for r in regles)}-{sum(r['resultat'] == 'Perdu' for r in regles)}, {g:+.2f} $ à 1 $ par pari"
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    print(bilan(Carnet(sys.argv[1] if len(sys.argv) > 1 else "donnees").lignes))
