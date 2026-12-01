"""Entry point for the web server:  gunicorn wsgi:app   (or  python wsgi.py  to try the site locally)."""
import logging
import os

from app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = create_app()

if __name__ == "__main__":
    # local trial only: plain HTTP, so the session cookie must not require HTTPS
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    if os.environ.get("COOKIE_SECURE") is None:
        app.config["SESSION_COOKIE_SECURE"] = False
    app.run(host=host, port=port, threaded=True, debug=False)
