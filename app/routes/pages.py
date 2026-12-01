"""Public pages: the tool, one page per conversion, help, legal pages, files for search engines."""
from __future__ import annotations

import os
import time

from flask import Blueprint, Response, abort, current_app, jsonify, render_template, send_from_directory

from .. import content, reviews, spool
from ..formats import FORMATS, accepted_extensions
from ..web import absolute, cd, duration_fr

bp = Blueprint("pages", __name__)


def _tool(preset=None):
    cfg = cd().cfg
    return {
        "config": content.tool_config(cfg, preset),
        "accept": ",".join(accepted_extensions()),
        "languages": cfg.ocr_languages(),
    }


def _promise():
    cfg = cd().cfg
    return {"keep": duration_fr(cfg.ANON_KEEP_MINUTES * 60), "grace": duration_fr(cfg.LEAVE_GRACE_SECONDS)}


@bp.get("/")
def home():
    cfg = cd().cfg
    return render_template(
        "home.html",
        tool=_tool(),
        promise=_promise(),
        faq=content.faq_general(cfg),
        popular=[content.LANDING_BY_SLUG[s] for s in content.POPULAR],
        groups=content.format_groups(),
        formats=FORMATS,
        rating=reviews.summary(cd().db) if cfg.REVIEWS_ENABLED else None,
        latest=reviews.published(cd().db, 3) if cfg.REVIEWS_ENABLED else [],
    )


@bp.get("/avis")
def reviews_page():
    cfg = cd().cfg
    if not cfg.REVIEWS_ENABLED:
        abort(404)
    return render_template("avis.html", rating=reviews.summary(cd().db), items=reviews.published(cd().db, 100), size_label=content.size_label)


@bp.get("/convertir/<slug>")
def landing(slug: str):
    page = content.LANDING_BY_SLUG.get(slug)
    if page is None:
        abort(404)
    cfg = cd().cfg
    others = [p for p in content.LANDINGS if p["slug"] != slug and (p["src"] == page["src"] or p["target"] == page["target"] or p["target"] == page["src"])][:8]
    return render_template(
        "landing.html",
        page=page,
        tool=_tool(page["target"]),
        promise=_promise(),
        faq=list(page["faq"]) + content.faq_general(cfg)[1:3],
        others=others,
        formats=FORMATS,
    )


@bp.get("/formats")
def formats():
    return render_template("formats.html", groups=content.format_groups(), landings=content.LANDINGS, formats=FORMATS)


@bp.get("/aide")
def help_page():
    return render_template("aide.html", faq=content.faq_general(cd().cfg), promise=_promise(), landings=content.LANDINGS)


@bp.get("/confidentialite")
def privacy():
    return render_template("legal/confidentialite.html", promise=_promise(), size_label=content.size_label)


@bp.get("/cookies")
def cookies():
    return render_template("legal/cookies.html")


@bp.get("/mentions-legales")
def legal():
    return render_template("legal/mentions.html")


@bp.get("/cgu")
def terms():
    return render_template("legal/cgu.html", promise=_promise(), size_label=content.size_label)


@bp.get("/contact")
def contact():
    return render_template("legal/contact.html")


# ---------------------------------------------------------------------- for search engines and ad networks
def _lastmod() -> str:
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "content.py")
    return time.strftime("%Y-%m-%d", time.gmtime(os.path.getmtime(path)))


@bp.get("/robots.txt")
def robots():
    lines = ["User-agent: *", "Disallow: /api/", "Disallow: /compte", "Disallow: /gestion", "", f"Sitemap: {absolute('/sitemap.xml')}", ""]
    return Response("\n".join(lines), mimetype="text/plain")


@bp.get("/sitemap.xml")
def sitemap():
    day = _lastmod()
    urls = [("/", "1.0"), ("/formats", "0.6"), ("/aide", "0.5")]
    urls += [(f"/convertir/{p['slug']}", "0.8") for p in content.LANDINGS]
    urls += [("/confidentialite", "0.3")]
    if cd().cfg.REVIEWS_ENABLED:
        urls += [("/avis", "0.4")]
    body = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for path, priority in urls:
        body.append(f"  <url><loc>{absolute(path)}</loc><lastmod>{day}</lastmod><priority>{priority}</priority></url>")
    body.append("</urlset>")
    return Response("\n".join(body) + "\n", mimetype="application/xml")


@bp.get("/ads.txt")
def ads_txt():
    text = current_app.extensions["cd"].ads.txt()
    if not text:
        abort(404)
    return Response(text, mimetype="text/plain")


@bp.get("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(current_app.static_folder, "img"), "favicon.ico", max_age=86400)


@bp.get("/sante")
def health():
    cfg = cd().cfg
    return jsonify(ok=True, en_attente=spool.queue_length(cfg.JOBS_DIR), en_cours=len(spool.running_tickets(cfg.JOBS_DIR)))
