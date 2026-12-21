"""Robot : ouvre l'app comme toi, sport par sport, pour que tout se fasse sans toi.

Lancé toutes les 10 minutes par GitHub Actions (.github/workflows/robot.yml), mais il n'ouvre l'app QUE :
- quelques minutes avant un match (15 à 35 min avant, donc 2 passages) : pour confirmer les picks avec les dernières cotes ;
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


ECART_MIN = 10  # tranche de 10 minutes : un seul passage par tranche (cron-job.org + cron GitHub de secours)


def autre_passage_recent() -> bool:
    """3.1 : vrai si une AUTRE exécution du robot a démarré il y a moins de ECART_MIN minutes (API GitHub).
    En cas de doute (pas de jeton, API muette), on répond non : le robot fait son travail normal."""
    jeton, depot, moi = os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    if not (jeton and depot and moi):
        return False
    try:
        url = f"https://api.github.com/repos/{depot}/actions/workflows/robot.yml/runs?per_page=10"
        req = Request(url, headers={"Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json"})
        with urlopen(req, timeout=15) as r:
            runs = json.load(r).get("workflow_runs", [])
        mien = next((x for x in runs if str(x.get("id")) == str(moi)), None)
        t_moi = datetime.fromisoformat(mien["created_at"].replace("Z", "+00:00")) if mien else datetime.now(timezone.utc)
        # phase 3 : doublon = une autre exécution démarrée AVANT moi dans la MÊME tranche de 10 minutes.
        # (avant : « moins de 8 min » pouvait faire sauter le passage complet de :00 si un passage avait eu lieu à :53)
        tranche = lambda t: (t.replace(second=0, microsecond=0) - timedelta(minutes=t.minute % 10))
        for x in runs:
            if str(x.get("id")) == str(moi) or x.get("conclusion") in ("cancelled", "skipped"):
                continue
            t = datetime.fromisoformat(str(x["created_at"]).replace("Z", "+00:00"))
            if t <= t_moi and tranche(t) == tranche(t_moi):
                return True
    except Exception as err:
        print(f"anti-doublon : API GitHub muette ({err})", flush=True)
    return False


def a_ouvrir(maintenant: datetime | None = None) -> list[str]:
    """Les sports à ouvrir maintenant (voir l'explication en haut)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    local = maintenant.astimezone(TZ)
    if os.environ.get("FORCER") != "1" and autre_passage_recent():
        print(f"{local:%H:%M} : un autre passage du robot a commencé dans la même tranche de {ECART_MIN} min -> rien (anti-doublon)",
              flush=True)
        return []
    # 3.1 : fenêtre de 10 min (réveil aux 10 min) -> UN SEUL passage complet par heure fixe
    if os.environ.get("FORCER") == "1" or (local.hour in HEURES_FIXES and local.minute < 10):
        print(f"{local:%H:%M} : passage complet", flush=True)
        return SPORTS
    choisis = []
    for sp in SPORTS:
        d = debuts(sp, maintenant)
        if d is None:
            continue                    # 3.1 : horaire inconnu -> on n'ouvre pas (prudence, pas de crédits dépensés)
        bientot = [x for x in d if timedelta(minutes=AVANT_MIN) < x - maintenant <= timedelta(minutes=AVANT_MAX)]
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
