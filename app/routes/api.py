"""The addresses the page's script talks to."""
from __future__ import annotations

import os
import time

from flask import Blueprint, g, jsonify, request, send_file, session

from .. import journal, mailer, reviews
from ..formats import FORMATS
from ..jobs import JobError
from ..security import api_guard, client_ip, same_origin
from ..web import cd, owner

bp = Blueprint("api", __name__, url_prefix="/api")
GONE = "Ce fichier n'existe plus : il a été supprimé."


@bp.post("/jobs")
@api_guard
def create_job():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify(error="Aucun fichier n'a été reçu."), 400
    path = getattr(upload.stream, "name", None)
    if not isinstance(path, str) or not os.path.isfile(path):
        return jsonify(error="Le fichier n'a pas pu être reçu. Réessayez."), 400
    upload.stream.flush()
    upload.stream.close()
    target = request.form.get("target", "")
    if target not in FORMATS:
        return jsonify(error="Choisissez le format de sortie."), 400
    who, device = owner(create=True), journal.device_of(request.headers.get("User-Agent", ""))
    try:
        job = cd().jobs.create(path, upload.filename, target, request.form.get("lang", "fra"), who, client_ip(), device)
    except JobError as exc:
        from ..jobs import display_name

        journal.add(cd().db, cd().cfg, name=display_name(upload.filename), target=target, status="refused", message=str(exc),
                    ip=client_ip(), device=device, user=who.user)
        return jsonify(error=str(exc)), exc.status
    return jsonify(job=job), 201


@bp.get("/jobs")
def list_jobs():
    who = owner()
    return jsonify(jobs=cd().jobs.live_for_visitor(who.visitor) if who.visitor else [])


@bp.get("/jobs/<job_id>")
def job_status(job_id: str):
    row = cd().jobs.owned(job_id, owner())
    if row is None:
        return jsonify(error=GONE, gone=True), 404
    return jsonify(job=cd().jobs.view(row))


@bp.get("/jobs/<job_id>/telecharger")
def download(job_id: str):
    jobs = cd().jobs
    row = jobs.owned(job_id, owner())
    if row is not None:
        jobs.view(row)
        row = jobs.get(job_id)
    if row is None or row["status"] != "done" or not row["out_path"] or not os.path.isfile(row["out_path"]):
        return jsonify(error=GONE, gone=True), 404
    ext = os.path.splitext(row["out_path"])[1].lower()
    mime = "application/zip" if ext == ".zip" else FORMATS[row["target"]].mime.split(";")[0]
    resp = send_file(row["out_path"], mimetype=mime, as_attachment=True, download_name=row["out_name"], max_age=0, conditional=True)
    # a converted page is only ever saved to the visitor's device, never displayed from this site
    resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


@bp.delete("/jobs/<job_id>")
@api_guard
def delete_job(job_id: str):
    jobs = cd().jobs
    row = jobs.owned(job_id, owner())
    if row is not None:
        jobs.delete(row)
    return jsonify(deleted=True)


@bp.post("/avis")
@api_guard
def leave_review():
    """A rating (1 to 5) and an optional comment, from a visitor who has just used the converter."""
    cfg, db = cd().cfg, cd().db
    if not cfg.REVIEWS_ENABLED:
        return jsonify(error="Les avis ne sont pas ouverts sur ce site."), 404
    visitor = session.get("v")
    if not visitor:
        return jsonify(error="Convertissez d'abord un fichier : les avis sont réservés aux personnes qui viennent d'utiliser le site."), 403
    data = request.get_json(silent=True) or request.form
    try:
        rating = int(data.get("rating", 0))
    except (TypeError, ValueError):
        rating = 0
    if rating < 1 or rating > 5:
        return jsonify(error="Choisissez une note de 1 à 5 étoiles."), 400
    if time.time() - float(session.get("avis") or 0) < 86400:
        return jsonify(error="Vous avez déjà donné votre avis aujourd'hui. Merci !"), 429
    if not cd().limiter.allow("avis:" + client_ip(), 5, 3600):
        return jsonify(error="Trop d'avis depuis cette connexion. Réessayez plus tard."), 429
    last = db.one("SELECT src_fmt, target FROM jobs WHERE visitor=? OR (user_id IS NOT NULL AND user_id=?) ORDER BY created_at DESC LIMIT 1", (visitor, g.user["id"] if g.user else None))
    about = f"{FORMATS[last['src_fmt']].label} vers {FORMATS[last['target']].label}" if last else ""
    waiting = reviews.add(db, rating, str(data.get("comment", "")), about)
    session["avis"] = time.time()
    if waiting and cfg.smtp_ready and cfg.CONTACT_EMAIL and cd().limiter.allow("avis-mail", 1, 3600):
        mailer.send(cfg, cfg.CONTACT_EMAIL, f"{cfg.SITE_NAME} : un commentaire attend votre relecture", f"Un visiteur a laissé un commentaire. Lisez-le puis publiez-le ou refusez-le ici :\n\n{cfg.SITE_URL}/gestion\n")
    return jsonify(ok=True, waiting=waiting), 201


@bp.post("/session/fin")
def session_end():
    """Sent by the browser when the visitor leaves: their converted files are deleted shortly after."""
    v = session.get("v")
    if v and same_origin():
        cd().jobs.end_visit(v)
    return "", 204


@bp.post("/session/ping")
@api_guard
def session_ping():
    return "", 204
