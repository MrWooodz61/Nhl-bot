"""Surveillance NBA (27 déc.) : un faux monde avec une horloge accélérée. Aucune vraie requête."""
import csv
import io
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import surveille as S

SITES = ["pinnacle", "fanduel", "draftkings", "betmgm", "bet99", "elabet", "fanatics", "prophetx", "unibet", "ballybet", "betparx", "sevenbet", "7bet", "courtside", "onyx", "heritage",
         "jazzsports"]
EQUIPE = {"Austin Reaves": 34, "Luka Doncic": 36, "Rui Hachimura": 28, "Walker Kessler": 27, "Bout Banc": 8}


def lignes(id_, v, stat="player_points"):
    """v : {site: {joueur: (ligne, over, under)}}"""
    return {"id": id_, "bookmakers": [{"key": s, "markets": [{"key": stat, "outcomes": [
        {"name": n, "description": j, "price": c, "point": l} for j, (l, a, b) in js.items() for n, c in (("Over", a), ("Under", b))]}]}
        for s, js in v.items()]}


class Monde:
    def __init__(self, tmp, debut="2026-12-28T21:00:00+00:00", match="2026-12-29T00:30:00+00:00", bloc=True, restantes=900):
        self.t = datetime.fromisoformat(debut).timestamp()
        self.match, self.bloc, self.restantes = match, bloc, restantes
        self.appels, self.envois, self.publies = [], [], []
        self.pdf, self.espn = {}, lambda t: {}
        self.v = lambda t: {s: {j: (18.5, -110, -110) for j in EQUIPE} for s in SITES}
        self.tmp = tmp
        with open(tmp / "cache_joueurs_nba.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["match_id", "equipe", "joueur", "MIN", "PTS", "REB", "AST", "3PT"])
            for _ in range(10):
                for j, m in EQUIPE.items():
                    w.writerow([1, "LAL", j, m, m / 2, 3, 3, 1])

    def http(self, url, params=None, brut=False):
        self.appels.append((self.t, url.split("?")[0]))
        if "ak-static" in url:
            for k, x in self.pdf.items():
                if k in url:
                    return 200, x.encode(), {}
            return 403, None, {}
        if "espn" in url:
            return 200, {"injuries": [{"injuries": [{"athlete": {"displayName": j}, "status": s} for j, s in self.espn(self.t).items()]}]}, {}
        self.restantes -= 1
        h = {"X-Requests-Remaining": str(self.restantes)}
        if url.endswith("/events"):
            return 200, [{"id": "a", "commence_time": self.match, "home_team": "Los Angeles Lakers", "away_team": "Memphis Grizzlies"}], h
        if "/events/" in url:
            return 200, lignes("a", self.v(self.t)), h
        return (200, [lignes("a", self.v(self.t))], h) if self.bloc else (404, None, h)

    def dormir(self, s):
        self.t += s

    def surv(self, monkeypatch=None):
        s = S.Surveillance(str(self.tmp), "CLE-SECRETE", self.http, lambda a, b: self.envois.append((self.t, a, b)) or True,
                           lambda f, m: self.publies.append((self.t, m)), horloge=lambda: self.t, dormir=self.dormir)
        return s

    def propline(self):
        return [a for a in self.appels if "prop-line" in a[1]]


@pytest.fixture
def pdf(monkeypatch):
    """pypdf remplacé : le « PDF » est déjà du texte."""
    class P:
        def __init__(self, b): self.x = b.read().decode()
        def extract_text(self): return self.x
    import types
    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=lambda b: types.SimpleNamespace(pages=[P(b)])))


def bouge(m, a_partir, quels, joueur="Austin Reaves", neuf=(22.5, -110, -110)):
    base = m.v
    def v(t):
        d = base(t)
        if t >= a_partir:
            for s in quels:
                d[s][joueur] = neuf
        return d
    m.v = v


STABLES = ["pinnacle", "fanduel", "draftkings", "betmgm"]


def test_rien_ne_bouge_aucune_alerte(tmp_path):
    m = Monde(tmp_path); s = m.surv()
    assert s.marcher() is False                       # s'arrête quand le match commence
    assert m.envois == [] and not (tmp_path / S.F_ALERTES).exists()


def test_mouvement_envoie_une_seule_alerte_et_note(tmp_path):
    m = Monde(tmp_path); t = m.t + 3600
    bouge(m, t, STABLES); s = m.surv(); s.marcher()
    assert len(m.envois) == 1
    quand, titre, texte = m.envois[0]
    assert quand - t <= 6 * 60                        # moins de 6 minutes après le mouvement
    assert "Reaves" in titre and "18.5 → 22.5" in texte and "Bet99 : 18.5" in texte and "pas encore bougé" in texte and "bet365" in texte
    l = list(csv.DictReader(open(tmp_path / S.F_ALERTES, encoding="utf-8")))
    assert len(l) == 1 and l[0]["sens"] == "plus" and l[0]["envoyee"] == "oui" and l[0]["bet99_suit_min"] == "plus de 60"


def test_bet99_qui_suit_est_chronometre(tmp_path):
    m = Monde(tmp_path); t = m.t + 3600
    bouge(m, t, STABLES); bouge(m, t + 25 * 60, ["bet99"]); m.surv().marcher()
    l = list(csv.DictReader(open(tmp_path / S.F_ALERTES, encoding="utf-8")))
    assert len(l) == 1 and 18 <= int(l[0]["bet99_suit_min"]) <= 32


@pytest.mark.parametrize("quels", [["fanatics", "prophetx", "pinnacle", "fanduel"], ["unibet", "ballybet", "betparx", "pinnacle"], ["bet99", "elabet", "pinnacle", "fanduel"], ["sevenbet", "7bet", "pinnacle", "fanduel"], ["draftkings", "courtside", "onyx", "pinnacle"], ["heritage", "jazzsports", "pinnacle"]])
def test_sites_bruyants_copies_et_cibles_ne_confirment_pas(tmp_path, quels):
    m = Monde(tmp_path); bouge(m, m.t + 3600, quels); m.surv().marcher()
    assert m.envois == []


def test_petit_mouvement_et_joueur_du_banc_ignores(tmp_path):
    m = Monde(tmp_path)
    bouge(m, m.t + 3600, STABLES, neuf=(18.5, -120, 100)); bouge(m, m.t + 3600, STABLES, joueur="Bout Banc")
    m.surv().marcher()
    assert m.envois == []


def test_prix_qui_bouge_sans_changer_de_ligne(tmp_path):
    m = Monde(tmp_path); bouge(m, m.t + 3600, STABLES, neuf=(18.5, 160, -200)); m.surv().marcher()
    assert len(m.envois) == 1 and "moins de 18.5" in m.envois[0][2]


def test_plusieurs_joueurs_un_seul_message(tmp_path):
    m = Monde(tmp_path)
    for j in ("Austin Reaves", "Rui Hachimura"):
        bouge(m, m.t + 3600, STABLES, joueur=j)
    m.surv().marcher()
    assert len(m.envois) == 1 and "et 1 autre" in m.envois[0][1]
    assert len(list(csv.DictReader(open(tmp_path / S.F_ALERTES, encoding="utf-8")))) == 2


RAPPORT = ("Injury Report: 12/28/26 05:30 PM\nPage 1 of 4\nGame Date Game Time Matchup Team Player Name Current Status Reason\n"
           "12/28/2026 07:30 (ET) MEM@LAL Memphis Grizzlies NOT YET SUBMITTED\nLos Angeles Lakers Doncic, Luka {}\nInjury/Illness - Left\nCalf; Strain\n"
           "12/29/2026 07:00 (ET) LAL@DEN Los Angeles Lakers Reaves, Austin Out Injury/Illness - Rest\n")


def test_rapport_nba_absence_alerte_et_cause(tmp_path, pdf):
    m = Monde(tmp_path)
    m.pdf = {"04_00PM": RAPPORT.format("Questionable"), "05_30PM": RAPPORT.format("Out")}
    t530 = datetime.fromisoformat("2026-12-28T22:30:00+00:00").timestamp()
    bouge(m, t530 + 12 * 60, STABLES)
    m.surv().marcher()
    titres = [x[1] for x in m.envois]
    assert len(titres) == 2 and "Luka Doncic absent" in titres[0] and "Reaves" in titres[1]
    assert m.envois[0][0] - t530 < 120 and "Austin Reaves plus de 18.5 points" in m.envois[0][2]
    assert "Luka Doncic absent" in m.envois[1][2]


def test_rapport_du_lendemain_ignore_et_mots_colles():
    c = S.joueurs_connus([{"joueur": j, "equipe": "LAL", "MIN": 30, "PTS": 10} for j in ("Luka Dončić", "Austin Reaves", "Scotty Pippen Jr.", "De'Andre Hunter")])
    t = RAPPORT.format("Out") .replace("12/29", "Pippen Jr., Scotty Doubtful x Hunter, De'Andre Available\n12/29")
    veut = {"luka doncic": "out", "scotty pippen": "doubtful", "deandre hunter": "available"}
    assert S.lire_rapport(t, c, date(2026, 12, 28)) == veut
    assert S.lire_rapport(t.replace(" ", ""), c, date(2026, 12, 28)) == veut


def test_espn_en_retard_ne_contredit_pas_le_rapport(tmp_path, pdf):
    m = Monde(tmp_path); m.espn = lambda t: {"Luka Doncic": "Out"}
    m.pdf = {"04_00PM": RAPPORT.format("Questionable"), "05_30PM": RAPPORT.format("Available")}
    m.surv().marcher()
    assert m.envois == []


def test_espn_seul_en_plan_b(tmp_path):
    m = Monde(tmp_path); t = m.t + 3600
    m.espn = lambda x: {"Luka Doncic": "Out"} if x >= t else {"Luka Doncic": "Day-To-Day"}
    m.surv().marcher()
    assert len(m.envois) == 1 and "ESPN" in m.envois[0][2]


def test_budget_bloc_et_un_par_un(tmp_path):
    m = Monde(tmp_path, debut="2026-12-28T16:00:00+00:00"); m.surv().marcher()
    assert len(m.propline()) <= S.PLAFOND_JOUR and len(m.propline()) > 40
    m2 = Monde(tmp_path, bloc=False); m2.surv().marcher()
    assert len(m2.propline()) <= S.PLAFOND_JOUR


def test_reserve_du_robot(tmp_path):
    m = Monde(tmp_path, restantes=S.RESERVE_ROBOT + 6); m.surv().marcher()
    avant = [a for a in m.propline() if datetime.fromtimestamp(a[0], timezone.utc).day == 28]
    assert len(avant) <= 7                            # s'arrête à la réserve, le robot garde ses requêtes


def test_budget_garde_entre_les_relais(tmp_path):
    m = Monde(tmp_path)
    (tmp_path / S.F_ETAT).write_text(json.dumps({"jour_utc": "2026-12-28", "requetes": S.PLAFOND_JOUR}))
    s = m.surv(); s.tour()
    assert m.propline() == []


def test_relais_avant_6_heures(tmp_path):
    m = Monde(tmp_path, debut="2026-12-28T16:00:00+00:00", match="2026-12-29T03:30:00+00:00"); t0 = m.t
    assert m.surv().marcher() is True and m.t - t0 < 5.6 * 3600


def test_trop_tot_ne_reste_pas_allume(tmp_path):
    m = Monde(tmp_path, debut="2026-12-28T12:00:00+00:00")
    assert m.surv().marcher() is False and m.propline() == []


def test_panne_temporaire_puis_reprise(tmp_path):
    m = Monde(tmp_path); t = m.t; vrai = m.http
    def http(url, *a, **k):
        if t + 600 < m.t < t + 1000:
            raise RuntimeError("https://x?apiKey=CLE-SECRETE")
        return vrai(url, *a, **k)
    m.http = http; bouge(m, t + 3600, STABLES); m.surv().marcher()
    assert len(m.envois) == 1


def test_panne_totale_s_arrete_sans_montrer_la_cle(tmp_path, capsys):
    m = Monde(tmp_path)
    def http(*a, **k):
        raise RuntimeError("https://x?apiKey=CLE-SECRETE")
    m.http = http
    with pytest.raises(SystemExit):
        m.surv().marcher()
    assert "CLE-SECRETE" not in capsys.readouterr().out


def test_n_ecrit_que_ses_fichiers(tmp_path):
    m = Monde(tmp_path); (tmp_path / "bankroll_nba.csv").write_text("intact")
    bouge(m, m.t + 3600, STABLES); m.surv().marcher()
    assert {p.name for p in tmp_path.iterdir()} == {"cache_joueurs_nba.csv", "bankroll_nba.csv", S.F_ALERTES, S.F_ETAT, S.ecarts.JOURNAL}
    assert (tmp_path / "bankroll_nba.csv").read_text() == "intact"


def test_signe_de_vie_a_l_heure(tmp_path):
    m = Monde(tmp_path); m.surv().marcher()
    assert len(m.publies) >= 3 and "dernier_signe" in json.loads((tmp_path / S.F_ETAT).read_text())


def test_essai_n_envoie_et_n_ecrit_rien(tmp_path, pdf):
    m = Monde(tmp_path); m.pdf = {"04_00PM": RAPPORT.format("Out")}; m.espn = lambda t: {"Luka Doncic": "Out"}
    s = S.Surveillance(str(tmp_path), "x", m.http, lambda *a: m.envois.append(a), lambda *a: m.publies.append(a), horloge=lambda: m.t, essai=True)
    assert S.essai(s) == 0 and m.envois == [] and m.publies == [] and not (tmp_path / S.F_ETAT).exists()


def test_bet365_du_robot_dans_l_alerte(tmp_path):
    m = Monde(tmp_path)
    (tmp_path / "compare_props_nba_2026-12-28.csv").write_text("jour,heure,match,joueur,stat,ligne,n_sites,n_avis,p_plus,bet365_plus,bet365_moins\n"
        "2026-12-28,14:02,MEM @ LAL,Austin Reaves,player_points,18.5,5,4,0.5,-112,-118\n2026-12-28,14:02,MEM @ LAL,Austin Reaves,player_points,24.5,5,4,0.2,,\n")
    bouge(m, m.t + 3600, STABLES); m.surv().marcher()
    assert "bet365 : 18.5 à 14:02" in m.envois[0][2]


def test_ligne_retiree_par_le_site_ignoree():
    e = lignes("a", {"bet99": {"Austin Reaves": (18.5, -110, -110)}, "pinnacle": {"Austin Reaves": (18.5, -110, -110)}})
    for b, vu in zip(e["bookmakers"], ("2026-12-28T22:00:00Z", "2026-12-28T22:30:00Z")):
        b["markets"][0]["last_update"] = "2026-12-28T22:30:00Z"
        for o in b["markets"][0]["outcomes"]:
            o["last_seen_at"] = vu
    assert list(S.lire_lignes([e])[("a", "player_points", "austin reaves")]["sites"]) == ["pinnacle"]
