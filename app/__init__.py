"""ConvertirDoc: a document conversion website.

    from app import create_app
    app = create_app()
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from datetime import timedelta
from types import SimpleNamespace
from typing import Optional

from flask import Flask, Request, g, jsonify, render_template, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import content, settings, spool
from .config import Config
from .db import DB
from .jobs import Janitor, Jobs
from .security import RateLimiter, apply_headers, client_ip, csrf_token
from .visits import Visits
from .web import Ads, absolute, asset, date_fr, duration_fr, filesize, todo

log = logging.getLogger("convertirdoc")


class UploadRequest(Request):
    """Uploads are written straight into the job folder's "incoming" directory, then moved
    into their job without being copied: a document only ever exists in that one place."""

    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        from flask import current_app

        cfg = current_app.config["CD"]
        path = os.path.join(cfg.JOBS_DIR, "incoming", secrets.token_urlsafe(18))
        fh = open(path, "wb+")
        self.__dict__.setdefault("_cd_incoming", []).append((path, fh))
        return fh


def create_app(cfg: Optional[Config] = None, background: bool = True) -> Flask:
    cfg = cfg or Config()
    cfg.ensure_dirs()
    spool.prepare(cfg.JOBS_DIR)

    app = Flask(__name__)
    app.request_class = UploadRequest
    app.config.update(
        CD=cfg,
        SECRET_KEY=cfg.load_secret(),
        MAX_CONTENT_LENGTH=cfg.max_file_bytes + 2 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=256 * 1024,
        SESSION_COOKIE_NAME="cd_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cfg.COOKIE_SECURE,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SEND_FILE_MAX_AGE_DEFAULT=31536000,
    )
    app.json.ensure_ascii = False
    if cfg.TRUST_PROXY:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db = DB(cfg.db_path)
    db.init()
    settings.load(db, cfg)          # what the owner changed from the admin pages
    limiter = RateLimiter()
    jobs = Jobs(cfg, db, limiter)
    visits = Visits(db)
    app.extensions["cd"] = SimpleNamespace(cfg=cfg, db=db, jobs=jobs, limiter=limiter, ads=Ads(cfg), visits=visits, janitor=None, daemon=None)

    from .routes import account, admin, api, pages

    app.register_blueprint(admin.bp)
    app.register_blueprint(pages.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(account.bp)

    # ------------------------------------------------------------------ each request
    @app.before_request
    def _who():
        g.user = None
        if request.endpoint == "static":
            return
        uid = session.get("uid")
        if uid:
            user = db.one("SELECT * FROM users WHERE id=?", (uid,))
            if user is not None and user["session_version"] == session.get("sv"):
                g.user = user
                if time.time() - user["last_seen_at"] > 3600:
                    db.run("UPDATE users SET last_seen_at=? WHERE id=?", (int(time.time()), uid))
            else:
                session.pop("uid", None)
                session.pop("sv", None)
        endpoint = request.endpoint or ""
        counted = endpoint.startswith(("pages.", "account.")) and endpoint not in ("pages.robots", "pages.sitemap", "pages.ads_txt", "pages.favicon", "pages.health")
        if cfg.VISITS_ENABLED and request.method == "GET" and counted:
            visits.record(client_ip(), request.headers.get("User-Agent", ""), g.user is not None)
        visitor = session.get("v")
        if visitor and request.endpoint != "api.session_end":
            # any sign of life cancels the deletion scheduled when the visitor seemed to leave
            if db.one("SELECT 1 FROM pending_ends WHERE visitor=?", (visitor,)):
                jobs.still_here(visitor)

    @app.after_request
    def _headers(resp):
        if cfg.NOINDEX:
            resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return apply_headers(resp)

    @app.teardown_request
    def _cleanup(_exc):
        # an upload that did not become a conversion is deleted at once
        for path, fh in request.__dict__.get("_cd_incoming", []):
            try:
                fh.close()
            except Exception:
                pass
            try:
                os.remove(path)
            except OSError:
                pass

    # ------------------------------------------------------------------ templates
    ads = app.extensions["cd"].ads

    @app.context_processor
    def _context():
        return {
            "cfg": cfg,
            "site_name": cfg.SITE_NAME,
            "ads": ads,
            "user": g.get("user"),
            "asset": asset,
            "absolute": absolute,
            "canonical": absolute(request.path),
            "csrf_token": csrf_token,
            "todo": todo,
            "year": time.strftime("%Y"),
            "legal_incomplete": bool(cfg.legal_missing),
            "motto": content.MOTTO if cfg.REVIEWS_ENABLED else "",
            "name_parts": cfg.SITE_NAME.rsplit(" ", 1) if " " in cfg.SITE_NAME else [cfg.SITE_NAME],
        }

    app.jinja_env.filters["filesize"] = filesize
    app.jinja_env.filters["date_fr"] = date_fr
    app.jinja_env.filters["duration_fr"] = duration_fr
    app.jinja_env.trim_blocks = True
    app.jinja_env.lstrip_blocks = True

    # ------------------------------------------------------------------ errors
    messages = {
        400: ("Requête incorrecte", "Cette demande n'a pas pu être traitée."),
        403: ("Accès refusé", "Vous n'avez pas accès à cette page."),
        404: ("Page introuvable", "Cette page n'existe pas ou n'existe plus."),
        405: ("Action impossible", "Cette action n'est pas possible ici."),
        413: ("Fichier trop lourd", f"Ce fichier dépasse la taille maximale de {cfg.MAX_FILE_MB} Mo."),
        429: ("Trop de demandes", "Trop de demandes en peu de temps. Réessayez dans un moment."),
        500: ("Erreur du site", "Une erreur s'est produite de notre côté. Réessayez dans un moment."),
        503: ("Service indisponible", "Le service est momentanément indisponible. Réessayez dans un moment."),
    }

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        code = exc.code or 500
        title, text = messages.get(code, messages[500])
        if code == 400 and exc.description and "formulaire" in str(exc.description):
            text = str(exc.description)
        if request.path.startswith("/api/"):
            return jsonify(error=text), code
        return render_template("error.html", code=code, title=title, text=text), code

    @app.errorhandler(Exception)
    def _crash(exc: Exception):
        log.exception("unexpected error")
        title, text = messages[500]
        if request.path.startswith("/api/"):
            return jsonify(error=text), 500
        return render_template("error.html", code=500, title=title, text=text), 500

    # ------------------------------------------------------------------ background work
    if background:
        jobs.recover()
        janitor = Janitor(jobs, every=cfg.JANITOR_SECONDS)
        janitor.start()
        app.extensions["cd"].janitor = janitor
        if cfg.EMBEDDED_WORKER:
            from .daemon import Daemon

            daemon = Daemon(cfg.JOBS_DIR, cfg.JOB_WORKERS, cfg.JOB_TIMEOUT)
            stop = threading.Event()
            threading.Thread(target=daemon.run_forever, args=(stop,), daemon=True, name="conversions").start()
            app.extensions["cd"].daemon = SimpleNamespace(instance=daemon, stop=stop)
    missing = cfg.legal_missing
    if missing:
        log.warning("legal notices incomplete, still to provide: %s", ", ".join(missing))
    return app
