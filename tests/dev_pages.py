"""Developer check: load every page once and report status codes (no long tracebacks)."""
import logging, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp()); os.environ.setdefault("JOBS_DIR", tempfile.mkdtemp()); os.environ.setdefault("COOKIE_SECURE", "0")
logging.disable(logging.CRITICAL)
from app import create_app
from app import content
app = create_app(background=False)
app.testing = False
c = app.test_client()
paths = ["/", "/formats", "/aide", "/confidentialite", "/cookies", "/mentions-legales", "/cgu", "/contact", "/robots.txt", "/sitemap.xml", "/ads.txt", "/favicon.ico", "/sante", "/compte", "/compte/connexion", "/compte/inscription", "/compte/mot-de-passe-oublie", "/compte/reinitialiser/xyz", "/api/jobs", "/inconnu"] + ["/convertir/" + p["slug"] for p in content.LANDINGS]
bad = 0
for path in paths:
    try:
        r = c.get(path)
        code = r.status_code
    except Exception as exc:
        code = f"EXC {type(exc).__name__}: {str(exc)[:120]}"
    expected = {"/compte": 302, "/ads.txt": 404 if os.environ.get("ADS_PROVIDER", "none") == "none" and not os.environ.get("ADS_TXT") else 200, "/inconnu": 404, "/compte/reinitialiser/xyz": 400}.get(path, 200)
    if code != expected:
        bad += 1
        body = r.get_data(as_text=True) if not isinstance(code, str) else ""
        print("PROBLEME", code, path, body[:0])
print(len(paths), "pages,", bad, "problème(s)")
if bad:
    import traceback
    logging.disable(logging.NOTSET)
    app.config["PROPAGATE_EXCEPTIONS"] = True
    for path in paths:
        try:
            c.get(path)
        except Exception as exc:
            tb = traceback.extract_tb(exc.__traceback__)[-1]
            print(path, "->", type(exc).__name__, str(exc)[:200], "@", tb.filename.split("/")[-1], tb.lineno)
            break
