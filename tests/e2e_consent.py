"""Browser check of the advertising choice (the site's own banner) and of the ad placements.

    python3 tests/e2e_consent.py <screenshots dir>"""
import os, shutil, signal, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
shots = Path(sys.argv[1]); shots.mkdir(parents=True, exist_ok=True)
results = []

def ok(name, cond, detail=""):
    results.append(bool(cond)); print(("OK   " if cond else "ECHEC"), name, detail)

def serve(port, **extra):
    data, jobs = tempfile.mkdtemp(prefix="cd-data-"), tempfile.mkdtemp(prefix="cd-jobs-")
    env = dict(os.environ, DATA_DIR=data, JOBS_DIR=jobs, COOKIE_SECURE="0", PORT=str(port), **extra)
    proc = subprocess.Popen([sys.executable, "wsgi.py"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/sante", timeout=1); break
        except Exception:
            time.sleep(0.25)
    return proc, data, jobs

def stop(proc, *dirs):
    proc.send_signal(signal.SIGTERM)
    try: proc.wait(5)
    except Exception: proc.kill()
    for d in dirs: shutil.rmtree(d, ignore_errors=True)

PHONE = dict(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="fr-FR")
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])

    # ---- 1. the site's own banner, with another network's code
    proc, data, jobs = serve(8124, ADS_PROVIDER="custom")
    os.makedirs(os.path.join(data, "ads"))
    for name in ("haut", "outil", "contenu1", "bas"):
        open(os.path.join(data, "ads", name + ".html"), "w").write(f"<div class='annonce-test' data-emplacement='{name}'>Annonce de démonstration</div>")
    try:
        ctx = browser.new_context(**PHONE); page = ctx.new_page()
        page.goto("http://127.0.0.1:8124/"); page.wait_for_load_state("networkidle")
        ok("bandeau affiché à la première visite", page.locator("#consent").is_visible())
        ok("aucune annonce avant le choix", page.locator(".annonce-test").count() == 0)
        ok("aucun cookie avant le choix", ctx.cookies() == [])
        a, b = page.locator("[data-consent-choice='0']").bounding_box(), page.locator("[data-consent-choice='1']").bounding_box()
        ok("« Tout refuser » et « Tout accepter » de même taille, côte à côte", abs(a["width"] - b["width"]) < 2 and abs(a["height"] - b["height"]) < 2 and abs(a["y"] - b["y"]) < 2, f"{a['width']:.0f}x{a['height']:.0f} / {b['width']:.0f}x{b['height']:.0f}")
        page.screenshot(path=str(shots / "20-bandeau-consentement.png"))
        page.click("[data-consent-choice='0']")
        ok("refus : bandeau fermé, aucune annonce", not page.locator("#consent").is_visible() and page.locator(".annonce-test").count() == 0)
        ok("refus mémorisé", [c["value"] for c in ctx.cookies() if c["name"] == "cd_consent"] == ["0"])
        page.goto("http://127.0.0.1:8124/aide"); page.wait_for_load_state("networkidle")
        ok("la question n'est pas reposée à la page suivante", not page.locator("#consent").is_visible())
        page.click("footer [data-cookie-settings]")
        ok("« Gérer mes cookies » rouvre le choix", page.locator("#consent").is_visible())
        page.click("[data-consent-choice='1']"); page.wait_for_load_state("networkidle"); time.sleep(0.5)
        ok("accord : les annonces apparaissent", page.locator(".annonce-test").count() >= 1, str(page.locator(".annonce-test").count()))
        page.goto("http://127.0.0.1:8124/compte/connexion")
        ok("pas d'annonce sur les pages de compte", page.locator(".annonce-test").count() == 0)
        ctx.close()
    finally:
        stop(proc, data, jobs)

    # ---- 2. where the ads go (placeholders)
    proc, data, jobs = serve(8125, ADS_PREVIEW="1")
    try:
        ctx = browser.new_context(**PHONE); page = ctx.new_page()
        page.goto("http://127.0.0.1:8125/"); page.wait_for_load_state("networkidle")
        ok("emplacements visibles en mode aperçu (téléphone)", page.locator(".ad--preview:visible").count() == 5, str(page.locator(".ad--preview:visible").count()))
        page.screenshot(path=str(shots / "21-emplacements-telephone.png"), full_page=True)
        ctx.close()
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, locale="fr-FR"); page = ctx.new_page()
        page.goto("http://127.0.0.1:8125/"); page.wait_for_load_state("networkidle")
        ok("six emplacements sur ordinateur", page.locator(".ad--preview:visible").count() == 6, str(page.locator(".ad--preview:visible").count()))
        page.screenshot(path=str(shots / "22-emplacements-ordinateur.png"), full_page=True)
        over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        ok("pas de défilement horizontal avec les annonces", over <= 0, str(over))
        ctx.close()
    finally:
        stop(proc, data, jobs)
    browser.close()
print(f"\n{sum(results)}/{len(results)} vérifications réussies")
