"""
nhl_props.py — Outil de recherche NHL pour le pari sportif (style Props.cash)

Pour chaque match du jour :
  • Gardiens partants probables (estimation à partir des derniers départs + back-to-back)
  • Joueurs blessés des deux équipes
  • Player props des sportsbooks + taux de réussite L5 / L10 / saison + moyenne L10

Sources :
  - API officielle NHL (api-web.nhle.com)  -> calendrier, alignements, stats match par match  [gratuit, sans clé]
  - ESPN (site.api.espn.com)               -> blessures                                      [gratuit, non officiel]
  - PropLine (prop-line.com) ou The Odds API -> lignes de props                               [clé requise]

Installation :
    pip install requests

Clé (facultative : sans clé, tu as gardiens + blessés + stats) :
    export PROPLINE_API_KEY="ta_cle"    # ou ODDS_API_KEY pour The Odds API

Utilisation :
    python nhl_props.py                     # matchs d'aujourd'hui
    python nhl_props.py --date 2026-12-13
    python nhl_props.py --json > data.json  # pour brancher dans ton appli
"""

from __future__ import annotations

import argparse
import json
import os
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("America/Toronto")
ODDS_SPORT = "icehockey_nhl"

# Deux fournisseurs de cotes au même format (événements + cotes par événement)
PROPLINE_BASE = "https://api.prop-line.com/v1/sports/hockey_nhl"
ODDSAPI_BASE = f"https://api.the-odds-api.com/v4/sports/{ODDS_SPORT}"

# Marché (noms PropLine et The Odds API) -> stat calculée à partir d'une ligne du game log NHL
_points = lambda g: g.get("points", 0)
_goals = lambda g: g.get("goals", 0)
_saves = lambda g: (g.get("shotsAgainst") or 0) - (g.get("goalsAgainst") or 0)
SKATER_MARKETS = {
    "player_points": _points,
    "player_points_1plus": _points,
    "player_points_2plus": _points,
    "player_points_3plus": _points,
    "player_goals": _goals,
    "player_goals_2plus": _goals,
    "player_goals_3plus": _goals,
    "player_assists": lambda g: g.get("assists", 0),
    "player_shots_on_goal": lambda g: g.get("shots", 0),
    "player_power_play_points": lambda g: g.get("powerPlayPoints", 0),
}
GOALIE_MARKETS = {
    "player_total_saves": _saves,   # The Odds API
    "goalie_saves": _saves,         # PropLine
}
ALL_MARKETS = {**SKATER_MARKETS, **GOALIE_MARKETS}

DEFAULT_MARKETS = ["player_shots_on_goal", "player_points_1plus", "goalie_saves"]          # PropLine
ODDSAPI_DEFAULT_MARKETS = ["player_points", "player_shots_on_goal", "player_total_saves"]  # The Odds API


# ==========================================================================
# Modèles de données (faciles à convertir en JSON pour ton appli)
# ==========================================================================

@dataclass
class Injury:
    player: str
    team: str
    position: str
    status: str            # Out, Day-To-Day, Injured Reserve…
    injury: str
    return_date: str | None
    comment: str


@dataclass
class GoalieOutlook:
    player_id: int
    name: str
    starts_last_10: int
    started_last_game: bool
    record_season: str     # W-L-OTL sur ses départs
    sv_pct_last5: float | None
    gaa_last5: float | None
    injured: bool = False


@dataclass
class TeamReport:
    abbrev: str
    name: str
    probable_goalie: str | None
    goalie_confidence: str       # "élevée", "moyenne", "faible"
    goalie_note: str
    goalies: list[GoalieOutlook] = field(default_factory=list)
    injuries: list[Injury] = field(default_factory=list)


@dataclass
class Prop:
    player: str
    team: str
    market: str
    line: float
    over: int | None
    under: int | None
    book: str
    avg_l10: float | None = None
    hit_l5: float | None = None
    hit_l10: float | None = None
    hit_season: float | None = None
    games: int = 0
    flag: str = ""               # ex. "BLESSÉ", "PAS LE PARTANT PROBABLE"
    sites: list[dict] = field(default_factory=list)   # 22 déc. : cotes de tous les sites sur la même ligne


@dataclass
class GameReport:
    game_id: int
    start_local: str
    away: TeamReport
    home: TeamReport
    props: list[Prop] = field(default_factory=list)


# ==========================================================================
# API NHL officielle
# ==========================================================================

_MEMOIRE_LNH: dict[str, tuple[float, dict]] = {}   # partagée entre les visites (le serveur reste allumé)


class _CacheLNH:
    """Petit dictionnaire qui oublie les réponses trop vieilles. Les échecs ({}) ne sont jamais gardés."""
    def __contains__(self, path):
        v = _MEMOIRE_LNH.get(path)
        return bool(v) and time.time() - v[0] < _duree_memoire(path)

    def __getitem__(self, path):
        return _MEMOIRE_LNH[path][1]

    def __setitem__(self, path, data):
        if data:
            _MEMOIRE_LNH[path] = (time.time(), data)


def _duree_memoire(path: str) -> float:
    """Combien de temps garder une réponse de l'API LNH (en secondes)."""
    if "/roster/" in path:
        return 12 * 3600          # les alignements changent rarement
    if "/game-log/" in path:
        return 3 * 3600           # change seulement après un match
    return 8 * 60                 # horaire, scores : frais


class NHL:
    BASE = "https://api-web.nhle.com/v1"

    def __init__(self, pause: float = 0.15):
        self.s = requests.Session()
        self.pause = pause
        self._cache = _CacheLNH()

    def _get(self, path: str) -> dict:
        if path in self._cache:
            return self._cache[path]
        for essai in range(4):
            time.sleep(self.pause)  # rester poli avec l'API
            try:
                r = self.s.get(f"{self.BASE}{path}", timeout=20)
            except requests.RequestException:
                time.sleep(2)
                continue
            if r.status_code == 429:   # trop de requêtes : on attend puis on réessaie
                attente = r.headers.get("Retry-After")
                time.sleep(min(float(attente) if attente and attente.isdigit() else 2 * (essai + 1), 4.0))
                continue
            if r.status_code != 200:
                return {}
            data = r.json()
            self._cache[path] = data
            return data
        return {}   # l'API refuse encore : on continue sans cette donnée plutôt que de planter

    def games_on(self, day: date) -> list[dict]:
        data = self._get(f"/schedule/{day.isoformat()}")
        for d in data.get("gameWeek", []):
            if d.get("date") == day.isoformat():
                return [g for g in d.get("games", []) if g.get("gameType") in (2, 3)]
        return []

    def roster(self, team: str) -> dict:
        return self._get(f"/roster/{team}/current")

    def game_log(self, player_id: int, season: str, game_type: int = 2) -> list[dict]:
        """Matchs joués, du plus récent au plus ancien."""
        logs = self._get(f"/player/{player_id}/game-log/{season}/{game_type}").get("gameLog", [])
        return sorted(logs, key=lambda g: g.get("gameDate", ""), reverse=True)


def season_id(day: date) -> str:
    start = day.year if day.month >= 8 else day.year - 1
    return f"{start}{start + 1}"


def team_full_name(team: dict) -> str:
    return f"{team['placeName']['default']} {team['commonName']['default']}"


def player_name(p: dict) -> str:
    return f"{p['firstName']['default']} {p['lastName']['default']}"


# ==========================================================================
# Blessures (ESPN, non officiel)
# ==========================================================================

def fetch_injuries() -> dict[str, list[Injury]]:
    """Retourne {nom d'équipe normalisé: [Injury, ...]}."""
    url = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries"
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    out: dict[str, list[Injury]] = {}
    for team in r.json().get("injuries", []):
        team_name = team.get("displayName", "")
        rows = []
        for inj in team.get("injuries", []):
            a = inj.get("athlete", {})
            details = inj.get("details") or {}
            rows.append(Injury(
                player=a.get("displayName", "?"),
                team=team_name,
                position=(a.get("position") or {}).get("abbreviation", ""),
                status=inj.get("status", ""),
                injury=details.get("type", "") or (inj.get("type") or {}).get("description", ""),
                return_date=(details.get("returnDate") or None),
                comment=inj.get("shortComment", "") or "",
            ))
        out[norm(team_name)] = rows
    return out


# ==========================================================================
# Gardiens partants probables
# ==========================================================================

def goalie_outlook(nhl: NHL, team_abbrev: str, game_day: date, season: str,
                   injured_names: set[str]) -> tuple[list[GoalieOutlook], str | None, str, str]:
    goalies = nhl.roster(team_abbrev).get("goalies", [])
    logs = {g["id"]: nhl.game_log(g["id"], season) for g in goalies}

    # Dates des 10 derniers matchs de l'équipe (via les départs de ses gardiens)
    start_dates = sorted(
        {gl["gameDate"] for L in logs.values() for gl in L
         if gl.get("gamesStarted") and gl.get("teamAbbrev") == team_abbrev
         and gl["gameDate"] < game_day.isoformat()},
        reverse=True,
    )
    last10, last_game = set(start_dates[:10]), (start_dates[0] if start_dates else None)
    back_to_back = last_game == (game_day - timedelta(days=1)).isoformat()

    outlooks = []
    for g in goalies:
        L = [x for x in logs[g["id"]] if x["gameDate"] < game_day.isoformat()]
        starts = [x for x in L if x.get("gamesStarted")]
        team_starts = [x for x in starts if x.get("teamAbbrev") == team_abbrev]
        w = sum(1 for x in starts if x.get("decision") == "W")
        l = sum(1 for x in starts if x.get("decision") == "L")
        o = sum(1 for x in starts if x.get("decision") == "O")
        last5 = starts[:5]
        sa = sum(x.get("shotsAgainst") or 0 for x in last5)
        ga = sum(x.get("goalsAgainst") or 0 for x in last5)
        mins = sum(toi_minutes(x.get("toi")) for x in last5)
        name = player_name(g)
        outlooks.append(GoalieOutlook(
            player_id=g["id"],
            name=name,
            starts_last_10=sum(1 for x in team_starts if x["gameDate"] in last10),
            started_last_game=bool(last_game and any(x["gameDate"] == last_game for x in team_starts)),
            record_season=f"{w}-{l}-{o}",
            sv_pct_last5=round((sa - ga) / sa, 3) if sa else None,
            gaa_last5=round(ga * 60 / mins, 2) if mins else None,
            injured=norm(name) in injured_names,
        ))

    healthy = sorted([o for o in outlooks if not o.injured],
                     key=lambda o: o.starts_last_10, reverse=True)
    if not healthy:
        return outlooks, None, "faible", "Aucun gardien en santé trouvé"

    top = healthy[0]
    share = top.starts_last_10 / max(1, len(last10))
    note = f"{top.starts_last_10}/{len(last10)} départs récents"
    confidence = "élevée" if share >= 0.7 else "moyenne" if share >= 0.5 else "faible"

    if back_to_back and top.started_last_game and len(healthy) > 1:
        # Le partant joue souvent le 1er match d'un back-to-back et l'auxiliaire le 2e
        top = healthy[1]
        confidence = "moyenne"
        note = "Back-to-back : le partant habituel a joué hier, l'auxiliaire est probable"

    return outlooks, top.name, confidence, note


# ==========================================================================
# The Odds API
# ==========================================================================

class OddsAPI:
    """Client pour PropLine (défaut) ou The Odds API : mêmes routes /events et /events/{id}/odds."""

    def __init__(self, api_key: str, base: str = PROPLINE_BASE):
        self.key = api_key
        self.base = base.rstrip("/")
        self.s = requests.Session()
        self.remaining: str | None = None

    def _get(self, path: str, **params):
        params["apiKey"] = self.key
        r = self.s.get(f"{self.base}{path}", params=params, timeout=30)
        r.raise_for_status()
        self.remaining = r.headers.get("x-requests-remaining", self.remaining)
        try:
            import parallele
            parallele.noter_restantes(r.headers)
        except ImportError:
            pass
        return r.json()

    def events(self) -> list[dict]:
        return self._get("/events")

    def props(self, event_id: str, markets: list[str]) -> list[dict]:
        params = {"markets": ",".join(markets), "oddsFormat": "american"}
        if "the-odds-api" in self.base:
            params["regions"] = "us"
        data = self._get(f"/events/{event_id}/odds", **params)
        lines: dict[tuple, dict] = {}
        for book in data.get("bookmakers", []):
            book_name = book.get("title") or book.get("key", "?")
            for m in book.get("markets", []):
                for o in m.get("outcomes", []):
                    player, price = o.get("description"), o.get("price")
                    if player is None or price is None:
                        continue
                    point = o.get("point")
                    if point is None:
                        # Marchés « 1+ point », « 2+ buts »… : seuil N  ->  ligne N - 0.5
                        n = _plus_threshold(m["key"])
                        if n is None:
                            continue
                        point = n - 0.5
                    side = str(o.get("name", "")).lower()
                    k = (book_name, m["key"], player, float(point))
                    row = lines.setdefault(k, {"book": book_name, "market": m["key"],
                                               "player": player, "line": float(point),
                                               "over": None, "under": None})
                    if side in ("over", "yes"):
                        row["over"] = price
                    elif side in ("under", "no"):
                        row["under"] = price
        return list(lines.values())


def _plus_threshold(market: str) -> int | None:
    if market.endswith("plus"):
        digits = "".join(c for c in market.rsplit("_", 1)[-1] if c.isdigit())
        return int(digits) if digits else None
    return None


def match_odds_event(events: list[dict], home_name: str, away_name: str) -> dict | None:
    for e in events:
        if norm(e["home_team"]) == norm(home_name) and norm(e["away_team"]) == norm(away_name):
            return e
    return None


PAS_DES_BOOKS = ("prizepicks", "underdog", "sleeper", "dabble", "betr")   # sites fantasy : pas de vraies cotes
SITE_PREFERE = "bet365"   # ton site : sa ligne passe en premier (19 déc.)


def best_line(rows: list[dict]) -> list[dict]:
    """Un seul book par joueur/marché, sur la LIGNE PRINCIPALE : celle offerte des deux côtés (plus/moins)
    par le plus de sites. Les lignes alternatives (ex. plus de 0.5 tir à -400) faussaient les avantages.
    Ta ligne bet365 passe en premier si elle est sur la ligne principale."""
    groupes: dict[tuple, list[dict]] = {}
    for r in rows:
        if r.get("over") is not None:
            groupes.setdefault((norm(r["player"]), r["market"]), []).append(r)
    choix = []
    for lst in groupes.values():
        deux = [r for r in lst if r.get("under") is not None]
        base = deux or lst
        compte: dict[float, set] = {}
        for r in base:
            compte.setdefault(r["line"], set()).add(r["book"])
        ligne = max(compte, key=lambda l: (len(compte[l]), -l))
        sur_ligne = [r for r in base if r["line"] == ligne]
        pref = [r for r in sur_ligne if SITE_PREFERE and SITE_PREFERE in norm(str(r["book"]))]
        # 22 déc. : on garde aussi les cotes des autres sites sur la MÊME ligne (comparaison seulement : le site
        # choisi et sa cote ne changent pas)
        sites = [{"book": str(r["book"]), "over": r["over"], "under": r.get("under")} for r in lst
                 if r["line"] == ligne and not any(x in norm(str(r["book"])) for x in PAS_DES_BOOKS)]
        choix.append({**(pref[0] if pref else sur_ligne[0]), "sites": sites})
    return choix


# ==========================================================================
# Calculs
# ==========================================================================

def hit_rate(values: list[float], line: float, n: int | None = None) -> float | None:
    sample = values[:n] if n else values
    return round(sum(v > line for v in sample) / len(sample), 3) if sample else None


def build_prop(row: dict, logs: list[dict], team: str) -> Prop:
    is_goalie_market = row["market"] in GOALIE_MARKETS
    if is_goalie_market:
        logs = [g for g in logs if g.get("gamesStarted")]
    values = [ALL_MARKETS[row["market"]](g) for g in logs]
    return Prop(
        player=row["player"], team=team, market=row["market"].replace("player_", ""),
        line=row["line"], over=row["over"], under=row["under"], book=row["book"], sites=row.get("sites") or [],
        avg_l10=round(sum(values[:10]) / len(values[:10]), 2) if values else None,
        hit_l5=hit_rate(values, row["line"], 5),
        hit_l10=hit_rate(values, row["line"], 10),
        hit_season=hit_rate(values, row["line"]),
        games=len(values),
    )


# ==========================================================================
# Assemblage
# ==========================================================================

def build_reports(day: date, markets: list[str], odds_key: str | None,
                  odds_base: str = PROPLINE_BASE) -> tuple[list[GameReport], str | None]:
    nhl, season = NHL(), season_id(day)

    try:
        injuries_by_team = fetch_injuries()
    except requests.RequestException as e:
        print(f"[avertissement] blessures indisponibles : {e}")
        injuries_by_team = {}

    odds = OddsAPI(odds_key, odds_base) if odds_key else None
    events = odds.events() if odds else []

    reports = []
    games = nhl.games_on(day)

    def equipe(t):
        name = team_full_name(t)
        injuries = injuries_by_team.get(norm(name), [])
        injured_names = {norm(i.player) for i in injuries if i.status.lower() != "day-to-day"}
        goalies, probable, conf, note = goalie_outlook(nhl, t["abbrev"], day, season, injured_names)
        return TeamReport(t["abbrev"], name, probable, conf, note, goalies, injuries)

    # Gardiens des deux équipes de chaque match : 4 équipes à la fois (plus rapide, sans fâcher l'API)
    from concurrent.futures import ThreadPoolExecutor
    toutes = [g[side] for g in games for side in ("awayTeam", "homeTeam")]
    with ThreadPoolExecutor(max_workers=3) as ex:
        rapports_eq = dict(zip([id(t) for t in toutes], ex.map(equipe, toutes)))

    for g in games:
        teams = {side: rapports_eq[id(g[side])] for side in ("awayTeam", "homeTeam")}

        start = datetime.fromisoformat(g["startTimeUTC"].replace("Z", "+00:00")).astimezone(TZ)
        report = GameReport(g["id"], start.strftime("%H:%M"), teams["awayTeam"], teams["homeTeam"])

        if odds and day == datetime.fromisoformat(g["startTimeUTC"].replace("Z", "+00:00")).astimezone(TZ).date():
            ev = match_odds_event(events, report.home.name, report.away.name)
            if ev:
                # Associe chaque nom de joueur à son id NHL via les alignements des deux équipes
                ids: dict[str, tuple[int, str]] = {}
                for tr in (report.away, report.home):
                    r = nhl.roster(tr.abbrev)
                    for grp in ("forwards", "defensemen", "goalies"):
                        for p in r.get(grp, []):
                            ids[norm(player_name(p))] = (p["id"], tr.abbrev)

                injured = {norm(i.player): i.status for tr in (report.away, report.home) for i in tr.injuries}
                probables = {norm(n) for n in (report.away.probable_goalie, report.home.probable_goalie) if n}

                for row in best_line(odds.props(ev["id"], markets)):
                    key = norm(row["player"])
                    if key not in ids or row["market"] not in ALL_MARKETS:
                        continue
                    pid, team = ids[key]
                    try:
                        logs = nhl.game_log(pid, season)
                    except requests.RequestException:
                        continue
                    prop = build_prop(row, logs, team)
                    if key in injured:
                        prop.flag = f"BLESSÉ ({injured[key]})"
                    elif row["market"] in GOALIE_MARKETS and key not in probables:
                        prop.flag = "PAS LE PARTANT PROBABLE"
                    report.props.append(prop)

                report.props.sort(key=lambda p: (p.flag != "", -(p.hit_l10 or 0)))
        reports.append(report)

    return reports, (odds.remaining if odds else None)


# ==========================================================================
# Utilitaires
# ==========================================================================

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum())


def toi_minutes(toi: str | None) -> float:
    if not toi or ":" not in toi:
        return 0.0
    m, s = toi.split(":", 1)
    return int(m) + int(s) / 60


def pct(x: float | None) -> str:
    return "  - " if x is None else f"{x * 100:3.0f}%"


def print_report(reports: list[GameReport], remaining: str | None) -> None:
    if not reports:
        print("Aucun match NHL à cette date.")
        return
    for r in reports:
        print("=" * 78)
        print(f"{r.away.abbrev} @ {r.home.abbrev}   {r.start_local} (heure de Toronto)")
        print("-" * 78)
        for t in (r.away, r.home):
            print(f"[{t.abbrev}] Gardien probable : {t.probable_goalie or '?'}  "
                  f"(confiance {t.goalie_confidence} — {t.goalie_note})")
            for g in t.goalies:
                tag = " [BLESSÉ]" if g.injured else ""
                print(f"     {g.name:<22} départs L10: {g.starts_last_10:>2}  fiche {g.record_season:<8}"
                      f" Sv% L5: {g.sv_pct_last5 or '-':<6} MOY L5: {g.gaa_last5 or '-'}{tag}")
            if t.injuries:
                print(f"     Blessés :")
                for i in t.injuries:
                    ret = f", retour {i.return_date}" if i.return_date else ""
                    print(f"       - {i.player} ({i.position}) {i.status}{ret} {i.injury}")
            else:
                print("     Blessés : aucun signalé")
        if r.props:
            print("-" * 78)
            print(f"{'Joueur':<22}{'Marché':<16}{'Ligne':>6}{'Over':>6}{'Moy10':>7}"
                  f"{'L5':>6}{'L10':>6}{'Sais.':>6}  Note")
            for p in r.props:
                over = f"{p.over:+d}" if p.over is not None else "-"
                print(f"{p.player[:21]:<22}{p.market[:15]:<16}{p.line:>6.1f}{over:>6}"
                      f"{p.avg_l10 if p.avg_l10 is not None else '-':>7}"
                      f"{pct(p.hit_l5):>6}{pct(p.hit_l10):>6}{pct(p.hit_season):>6}  {p.flag}")
    if remaining is not None:
        print(f"\nRequêtes de cotes restantes : {remaining}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="AAAA-MM-JJ (défaut : aujourd'hui, heure de Toronto)")
    ap.add_argument("--markets", default=None,
                    help=f"marchés séparés par des virgules, parmi : {', '.join(ALL_MARKETS)}")
    ap.add_argument("--json", action="store_true", help="sortie JSON pour ton appli")
    args = ap.parse_args()

    day = date.fromisoformat(args.date) if args.date else datetime.now(TZ).date()
    if os.environ.get("PROPLINE_API_KEY"):
        key, base, default = os.environ["PROPLINE_API_KEY"], PROPLINE_BASE, DEFAULT_MARKETS
    else:
        key, base, default = os.environ.get("ODDS_API_KEY"), ODDSAPI_BASE, ODDSAPI_DEFAULT_MARKETS
    markets = [m.strip() for m in args.markets.split(",")] if args.markets else default
    reports, remaining = build_reports(day, markets, key, base)

    if args.json:
        print(json.dumps([asdict(r) for r in reports], ensure_ascii=False, indent=2))
    else:
        print_report(reports, remaining)


if __name__ == "__main__":
    main()
