"""Robot : ouvre l'app comme toi, sport par sport, pour que tout se fasse sans toi.

Lancé chaque heure par GitHub Actions (.github/workflows/robot.yml). À chaque passage, l'app :
choisit ou refait les picks, règle les paris terminés, note la cote finale (CLV) et sauvegarde.
Il ne mise jamais de vrai argent : il fait juste ce que l'app fait quand tu l'ouvres.
"""
import os
import sys
import time
from urllib.parse import quote

from playwright.sync_api import sync_playwright

APP = os.environ.get("APP_URL", "https://nhl-bot.streamlit.app").rstrip("/")
MDP = os.environ.get("MOT_DE_PASSE", "")
SPORTS = os.environ.get("SPORTS", "LNH,NBA,NFL,UFC").split(",")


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
    if not MDP:
        print("MOT_DE_PASSE manquant dans les secrets GitHub : le robot ne pourrait rien sauvegarder.")
        return 1
    ok = True
    with sync_playwright() as p:
        nav = p.chromium.launch()
        for sp in SPORTS:
            url = f"{APP}/?proprio={quote(MDP)}&sport={sp}"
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
