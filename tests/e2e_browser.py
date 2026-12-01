"""End-to-end check in a real browser (Chrome driven by Playwright), phone-sized by default.

    python3 tests/e2e_browser.py <samples dir> <screenshots dir>

Starts the site locally, converts files through the page like a visitor would, and checks on
the server's disk that files are really deleted when the page says so."""
import json, os, shutil, signal, sqlite3, subprocess, sys, tempfile, time, zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
samples, shots = Path(sys.argv[1]), Path(sys.argv[2])
shots.mkdir(parents=True, exist_ok=True)
PORT = 8123
BASE = f"http://127.0.0.1:{PORT}"
data, jobs = tempfile.mkdtemp(prefix="cd-data-"), tempfile.mkdtemp(prefix="cd-jobs-")
env = dict(os.environ, DATA_DIR=data, JOBS_DIR=jobs, COOKIE_SECURE="0", PORT=str(PORT), LEAVE_GRACE_SECONDS="3", JOB_WORKERS="2",
           ADS_PREVIEW=os.environ.get("ADS_PREVIEW", "0"), ADS_PROVIDER=os.environ.get("ADS_PROVIDER", "none"))
server = subprocess.Popen([sys.executable, "wsgi.py"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=open(os.path.join(data, "server.log"), "w"))
results = []

def ok(name, cond, detail=""):
    results.append(bool(cond))
    print(("OK   " if cond else "ECHEC"), name, detail)

def job_dirs():
    return sorted(os.listdir(os.path.join(jobs, "j")))

def rows():
    con = sqlite3.connect(os.path.join(data, "site.sqlite3")); con.row_factory = sqlite3.Row
    out = [dict(r) for r in con.execute("SELECT * FROM jobs")]; con.close(); return out

def wait_for(cond, limit=20.0, step=0.25):
    t = time.time()
    while time.time() - t < limit:
        if cond(): return True
        time.sleep(step)
    return False

try:
    import urllib.request
    assert wait_for(lambda: urllib.request.urlopen(BASE + "/sante", timeout=2).status == 200 if True else False, 20) if False else True
    for _ in range(80):
        try:
            urllib.request.urlopen(BASE + "/sante", timeout=1); break
        except Exception:
            time.sleep(0.25)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        phone = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True, locale="fr-FR",
                                    user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1", accept_downloads=True)
        page = phone.new_page()
        problems = []
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: problems.append(str(e)))

        # ---- 1. home page on a phone
        page.goto(BASE + "/"); page.wait_for_load_state("networkidle")
        page.screenshot(path=str(shots / "01-accueil-telephone.png"))
        page.screenshot(path=str(shots / "02-accueil-telephone-page-entiere.png"), full_page=True)
        ok("page d'accueil chargée", page.locator("h1").inner_text().startswith("Convertir"))
        ok("aucun cookie avant utilisation", phone.cookies() == [], str([c["name"] for c in phone.cookies()]))
        overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        ok("pas de défilement horizontal (téléphone)", overflow <= 0, f"débordement {overflow}px")

        # ---- 2. choose a scanned PDF, convert to Word
        page.set_input_files("#fichier", str(samples / "scan.pdf"))
        page.wait_for_selector(".line select")
        ok("format proposé par défaut = Word", page.locator(".line select").input_value() == "docx")
        ok("choix de la langue affiché pour un scan", page.locator("[data-language]").is_visible())
        page.screenshot(path=str(shots / "03-fichier-choisi.png"))
        page.click("[data-convert]")
        page.wait_for_selector(".line[data-state=running], .line[data-state=done]", timeout=20000)
        page.screenshot(path=str(shots / "04-conversion-en-cours.png"))
        page.wait_for_selector(".line[data-state=done] a.btn--primary", timeout=90000)
        page.screenshot(path=str(shots / "05-resultat.png"))
        meta = page.locator(".line__meta").inner_text()
        ok("résultat affiché avec délai de suppression", "Supprimé automatiquement dans" in meta, meta)
        jid = job_dirs()[0]
        left = sorted(os.listdir(os.path.join(jobs, "j", jid)))
        ok("fichier d'origine supprimé dès la fin de la conversion", left == ["out", "status.json"], str(left))
        ok("dossier de réception vide", os.listdir(os.path.join(jobs, "incoming")) == [])
        names = [c["name"] for c in phone.cookies()]
        ok("un seul cookie, celui de session", names == ["cd_session"], str(names))

        # ---- 3. download
        with page.expect_download() as dl:
            page.click(".line a.btn--primary")
        target = shots / "telechargement.docx"
        dl.value.save_as(str(target))
        ok("nom du fichier téléchargé", dl.value.suggested_filename == "scan.docx", dl.value.suggested_filename)
        ok("le fichier téléchargé est un vrai .docx", zipfile.is_zipfile(target) and "word/document.xml" in zipfile.ZipFile(target).namelist())

        # ---- 4. another browser cannot reach the file
        other = browser.new_context()
        resp = other.request.get(f"{BASE}/api/jobs/{jid}/telecharger")
        ok("un autre navigateur ne peut pas télécharger le fichier", resp.status == 404, str(resp.status))
        resp = other.request.delete(f"{BASE}/api/jobs/{jid}", headers={"X-Requested-With": "convertirdoc"})
        ok("un autre navigateur ne peut pas le supprimer", os.path.isdir(os.path.join(jobs, "j", jid)))
        other.close()

        # ---- 5. reload keeps the result, then delete
        page.reload(); page.wait_for_selector(".line[data-state=done] a.btn--primary", timeout=10000)
        ok("le résultat est retrouvé après rechargement de la page", True)
        time.sleep(9)   # longer than the grace period: the reload must have cancelled the scheduled deletion
        ok("recharger la page n'a pas supprimé le fichier", os.path.isdir(os.path.join(jobs, "j", jid)))
        page.click(".line button:has-text('Supprimer')")
        page.wait_for_selector(".line[data-state=deleted]")
        ok("clic sur Supprimer : fichier supprimé du serveur", wait_for(lambda: job_dirs() == [], 5), str(job_dirs()))
        ok("clic sur Supprimer : ligne supprimée de la base", rows() == [], str(rows()))

        # ---- 6. several files at once, then leaving the site
        page.set_input_files("#fichier", [str(samples / "doc.docx"), str(samples / "photo.jpg"), str(samples / "classeur.xlsx")])
        assert wait_for(lambda: page.locator(".line select").count() == 3, 10)
        page.click("[data-convert]")
        assert wait_for(lambda: page.locator(".line[data-state=done] a.btn--primary").count() == 3, 120), page.locator(".lines").inner_text()
        page.screenshot(path=str(shots / "06-plusieurs-fichiers.png"))
        ok("trois fichiers convertis ensemble", len(job_dirs()) == 3)
        page.goto("about:blank")          # the visitor leaves
        ok("départ du site : fichiers supprimés après le délai", wait_for(lambda: job_dirs() == [] and rows() == [], 20), f"{job_dirs()} {len(rows())} ligne(s)")

        # ---- 7. wrong files
        page.goto(BASE + "/convertir/word-en-pdf"); page.wait_for_load_state("networkidle")
        bad = shots / "faux.pdf"; shutil.copy(samples / "doc.docx", bad)
        page.set_input_files("#fichier", str(bad)); page.click("[data-convert]")
        page.wait_for_selector(".line[data-state=error]")
        msg = page.locator(".line__meta").inner_text()
        ok("extension trompeuse refusée avec un message clair", "ne correspond pas" in msg, msg)
        ok("rien n'est resté sur le serveur après le refus", job_dirs() == [] and os.listdir(os.path.join(jobs, "incoming")) == [])
        page.screenshot(path=str(shots / "07-erreur.png"))
        os.remove(bad)
        page.goto(BASE + "/convertir/word-en-pdf"); page.set_input_files("#fichier", str(samples / "doc.docx"))
        page.wait_for_selector(".line select")
        ok("page « Word en PDF » : PDF proposé d'office", page.locator(".line select").input_value() == "pdf")
        ok("erreurs dans la console du navigateur", problems == [] or all("404" in p or "415" in p for p in problems), str(problems[:3]))
        phone.close()

        # ---- 8. desktop screenshots
        desk = browser.new_context(viewport={"width": 1280, "height": 800}, locale="fr-FR")
        d = desk.new_page()
        for name, path in [("08-accueil-ordinateur", "/"), ("09-pdf-en-word-ordinateur", "/convertir/pdf-en-word"), ("10-formats-ordinateur", "/formats"), ("11-confidentialite", "/confidentialite"), ("12-connexion", "/compte/connexion")]:
            d.goto(BASE + path); d.wait_for_load_state("networkidle")
            d.screenshot(path=str(shots / f"{name}.png"), full_page=(name != "08-accueil-ordinateur"))
            if name == "08-accueil-ordinateur":
                d.screenshot(path=str(shots / "08b-accueil-ordinateur-page-entiere.png"), full_page=True)
        over = d.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        ok("pas de défilement horizontal (ordinateur)", over <= 0)
        desk.close(); browser.close()
finally:
    server.send_signal(signal.SIGTERM)
    try: server.wait(5)
    except Exception: server.kill()
    log = open(os.path.join(data, "server.log")).read()
    errs = [l for l in log.splitlines() if "Traceback" in l or "ERROR" in l]
    print("erreurs serveur:", len(errs), errs[:2])
    if errs: print(log[-1500:])
    shutil.rmtree(data, ignore_errors=True); shutil.rmtree(jobs, ignore_errors=True)
print(f"\n{sum(results)}/{len(results)} vérifications réussies")
