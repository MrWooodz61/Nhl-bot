"""Robot : ouvre l'app comme toi, sport par sport, pour que tout se fasse sans toi.

Lancé toutes les 10 minutes par GitHub Actions (.github/workflows/robot.yml), mais il n'ouvre l'app QUE :
- quelques minutes avant un match (15 à 35 min avant, donc 2 passages) : pour confirmer les picks avec les dernières cotes ;
- NFL, matchs avant 15 h, et premier match NBA ou LNH du jour s'il commence à 15 h 10 ou avant : aussi environ une heure
  avant, pour lire bet365 et Pinnacle et miser ;
- et à quelques heures fixes (8 h, 11 h, 14 h, 17 h, 20 h, 23 h, 2 h) : premiers picks et résultats des matchs finis.
Le reste du temps, il ne fait rien (rien à installer, ça prend quelques secondes). À chaque passage, l'app :
choisit ou refait les picks, règle les paris terminés, note la cote finale (CLV) et sauvegarde.
Il ne mise jamais de vrai argent : il fait juste ce que l'app fait quand tu l'ouvres.
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

APP = os.environ.get("APP_URL", "https://nhl-bot.streamlit.app").rstrip("/")
MDP = os.environ.get("MOT_DE_PASSE", "")
SPORTS = os.environ.get("SPORTS", "LNH,NBA,NFL,UFC").split(",")


ESPN = {"LNH": "hockey/nhl", "NBA": "basketball/nba", "NFL": "football/nfl", "UFC": "mma/ufc"}
HEURES_FIXES = (8, 11, 14, 17, 20, 23, 2)     # heure de l'Est ; 8 h = cotes du matin (plus d'erreurs à saisir)
NFL_MIN, NFL_MAX, NFL_AVANT = 62, 85, 15       # 24 déc. : NFL, match avant 15 h = un passage environ une heure avant (c'est là qu'on mise)
TOT_FIN = (15, 10)                             # 25 déc. : NBA et LNH, même chose pour le premier match du jour (une lecture sert à tous ces matchs)
AVANT_MIN, AVANT_MAX = 15, 35                  # minutes avant le match : 2 passages (réveil aux 10 min), pas plus, pour ménager les crédits
TZ = ZoneInfo("America/Toronto")


def debuts(sport: str, maintenant: datetime) -> list[datetime] | None:
    """Heures de début (UTC) des matchs d'aujourd'hui et de demain selon ESPN. None si ESPN ne répond pas."""
    out = []
    try:
        for j in (maintenant.astimezone(TZ).date(), maintenant.astimezone(TZ).date() + timedelta(days=1)):
            url = f"https://site.api.espn.com/apis/site/v2/sports/{ESPN[sport]}/scoreboard?dates={j:%Y%m%d}"
            with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                data = json.load(r)
            for ev in data.get("events", []):
                for comp in ev.get("competitions", []) or [ev]:
                    d = comp.get("date") or ev.get("date")
                    if d:
                        out.append(datetime.fromisoformat(str(d).replace("Z", "+00:00")))
    except Exception as err:
        print(f"{sport} : horaire ESPN illisible ({err}) -> on passe quand même", flush=True)
        return None
    return out


def a_ouvrir(maintenant: datetime | None = None) -> list[str]:
    """Les sports à ouvrir maintenant (voir l'explication en haut)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    local = maintenant.astimezone(TZ)
    if os.environ.get("FORCER") == "1" or (local.hour in HEURES_FIXES and local.minute < 15):
        print(f"{local:%H:%M} : passage complet", flush=True)
        return SPORTS
    choisis = []
    for sp in SPORTS:
        d = debuts(sp, maintenant)
        if d is None:
            choisis.append(sp)          # horaire inconnu : on ouvre quand même, par prudence
            continue
        bientot = [x for x in d if timedelta(minutes=AVANT_MIN) < x - maintenant <= timedelta(minutes=AVANT_MAX)]
        if sp == "NFL" and not bientot:
            bientot = [x for x in d if timedelta(minutes=NFL_MIN) < x - maintenant <= timedelta(minutes=NFL_MAX)
                       and x.astimezone(TZ).hour < NFL_AVANT]
        if sp in ("NBA", "LNH") and not bientot:
            bientot = [x for x in sorted(x for x in d if x.astimezone(TZ).date() == local.date())[:1]
                       if timedelta(minutes=NFL_MIN) < x - maintenant <= timedelta(minutes=NFL_MAX)
                       and (x.astimezone(TZ).hour, x.astimezone(TZ).minute) <= TOT_FIN]
        if bientot:
            print(f"{sp} : match à {min(bientot).astimezone(TZ):%H:%M} -> on confirme les picks", flush=True)
            choisis.append(sp)
    if not choisis:
        print(f"{local:%H:%M} : aucun match dans les 35 prochaines minutes, rien à faire", flush=True)
    return choisis


def attendre_fin(page, max_s: int = 360) -> bool:
    """Attend que Streamlit ait fini de travailler (le petit « Running… » disparaît)."""
    debut = time.time()
    calme = 0
    while time.time() - debut < max_s:
        # app endormie : bouton « Yes, get this app back up! »
        for f in [page] + list(page.frames):
            try:
                b = f.get_by_role("button", name="Yes, get this app back up!")
                if b.count():
                    b.first.click()
                    print("  app réveillée", flush=True)
            except Exception:
                pass
        occupe = False
        for f in page.frames:
            try:
                if f.locator('[data-testid="stStatusWidget"]').count() or f.locator('[data-testid="stSpinner"]').count():
                    occupe = True
            except Exception:
                pass
        pret = any(f.locator('[data-testid="stApp"]').count() for f in page.frames if not f.is_detached())
        calme = calme + 1 if (pret and not occupe) else 0
        if calme >= 5:                      # 10 secondes sans travail
            return True
        time.sleep(2)
    return False


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--plan":
        # 1re étape : décide quoi ouvrir (sans rien installer). Écrit la liste pour l'étape suivante.
        choisis = a_ouvrir()
        sortie = os.environ.get("GITHUB_OUTPUT")
        if sortie:
            with open(sortie, "a") as f:
                f.write(f"sports={','.join(choisis)}\n")
        return 0
    if not MDP:
        print("MOT_DE_PASSE manquant dans les secrets GitHub : le robot ne pourrait rien sauvegarder.")
        return 1
    from playwright.sync_api import sync_playwright
    ok = True
    with sync_playwright() as p:
        nav = p.chromium.launch()
        for sp in SPORTS:
            url = f"{APP}/?proprio={quote(MDP)}&sport={sp}&robot=1"   # robot=1 : lui seul dépense les requêtes
            page = nav.new_page()
            debut = time.time()
            try:
                page.goto(url, timeout=120_000)
                fini = attendre_fin(page)
                print(f"{sp} : {'fini' if fini else 'pas fini à temps'} en {time.time() - debut:.0f} s", flush=True)
                ok = ok and fini
            except Exception as err:
                print(f"{sp} : erreur {err}", flush=True)
                ok = False
            finally:
                page.close()
        nav.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
