"""Optional accounts: sign up, sign in, history, settings, export, deletion."""
from __future__ import annotations

import json
import time
from functools import wraps
from urllib.parse import urlsplit

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session, url_for

from .. import accounts, mailer
from ..security import check_form, client_ip
from ..web import absolute, cd, date_fr, owner

bp = Blueprint("account", __name__, url_prefix="/compte")


@bp.before_request
def _enabled():
    if not cd().cfg.ACCOUNTS_ENABLED:
        abort(404)
    g.no_store = True


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("account.login", suite=request.path))
        return view(*args, **kwargs)

    return wrapper


def _safe_next(target: str) -> str:
    parts = urlsplit(target or "")
    if target and not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("account.home")


def _sign_in(user, remember: bool) -> None:
    visitor = session.get("v")
    session.clear()
    session["uid"] = user["id"]
    session["sv"] = user["session_version"]
    if visitor:
        session["v"] = visitor
        cd().jobs.adopt(visitor, user)
    session.permanent = bool(remember)
    cd().db.run("UPDATE users SET last_seen_at=? WHERE id=?", (int(time.time()), user["id"]))


@bp.route("/inscription", methods=["GET", "POST"])
def signup():
    if g.user is not None:
        return redirect(url_for("account.home"))
    error, email = "", ""
    if request.method == "POST":
        check_form()
        email = request.form.get("email", "")
        if not cd().limiter.allow("signup:" + client_ip(), 6, 3600):
            error = "Trop de créations de compte depuis cette connexion. Réessayez plus tard."
        elif not request.form.get("accord"):
            error = "Cochez la case pour accepter les conditions d'utilisation."
        elif request.form.get("password", "") != request.form.get("password2", ""):
            error = "Les deux mots de passe ne sont pas identiques."
        else:
            try:
                user = accounts.create_user(cd().db, cd().cfg, email, request.form.get("password", ""))
            except accounts.AccountError as exc:
                error = str(exc)
            else:
                _sign_in(user, remember=False)
                flash("Votre compte est créé.")
                return redirect(url_for("account.home"))
    return render_template("account/signup.html", error=error, email=email, min_password=accounts.MIN_PASSWORD), (400 if error else 200)


@bp.route("/connexion", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("account.home"))
    error, email = "", ""
    nxt = request.values.get("suite", "")
    if request.method == "POST":
        check_form()
        email = request.form.get("email", "")
        limiter = cd().limiter
        if not limiter.allow("login:" + client_ip(), 20, 900) or not limiter.allow("login:" + accounts.clean_email(email), 8, 900):
            error = "Trop de tentatives. Réessayez dans un quart d'heure."
        else:
            user = accounts.authenticate(cd().db, email, request.form.get("password", ""))
            if user is None:
                error = "Adresse e-mail ou mot de passe incorrect."
            else:
                _sign_in(user, remember=bool(request.form.get("rester")))
                return redirect(_safe_next(nxt))
    return render_template("account/login.html", error=error, email=email, suite=nxt), (400 if error else 200)


@bp.post("/deconnexion")
def logout():
    check_form()
    visitor = session.get("v")
    if visitor:
        cd().jobs.delete_for_visitor(visitor)   # files not kept in the history go now
    session.clear()
    return redirect(url_for("pages.home"))


@bp.get("")
@login_required
def home():
    cfg = cd().cfg
    used = cd().jobs.usage(g.user["id"])
    return render_template(
        "account/account.html",
        history=cd().jobs.history(g.user["id"]),
        used=used,
        quota=cfg.quota_bytes,
        percent=min(100, round(used * 100 / cfg.quota_bytes)) if cfg.quota_bytes else 0,
    )


@bp.post("/reglages")
@login_required
def settings():
    check_form()
    keep = 1 if request.form.get("keep_files") else 0
    cd().db.run("UPDATE users SET keep_files=? WHERE id=?", (keep, g.user["id"]))
    flash("Réglage enregistré." if keep else "Réglage enregistré : vos prochains fichiers convertis ne seront plus conservés.")
    return redirect(url_for("account.home"))


@bp.post("/historique/supprimer")
@login_required
def history_delete():
    check_form()
    row = cd().jobs.owned(request.form.get("id", ""), owner())
    if row is not None:
        cd().jobs.delete(row)
        flash("Conversion supprimée.")
    return redirect(url_for("account.home"))


@bp.post("/historique/vider")
@login_required
def history_clear():
    check_form()
    cd().jobs.delete_for_user(g.user["id"])
    flash("Votre historique et tous vos fichiers ont été supprimés.")
    return redirect(url_for("account.home"))


@bp.post("/mot-de-passe")
@login_required
def password():
    check_form()
    if not cd().limiter.allow(f"pw:{g.user['id']}", 8, 900):
        flash("Trop de tentatives. Réessayez dans un quart d'heure.", "error")
        return redirect(url_for("account.home"))
    if accounts.authenticate(cd().db, g.user["email"], request.form.get("current", "")) is None:
        flash("Le mot de passe actuel est incorrect.", "error")
        return redirect(url_for("account.home"))
    new = request.form.get("password", "")
    try:
        if new != request.form.get("password2", ""):
            raise accounts.AccountError("Les deux nouveaux mots de passe ne sont pas identiques.")
        accounts.check_password_rules(new, g.user["email"])
    except accounts.AccountError as exc:
        flash(str(exc), "error")
        return redirect(url_for("account.home"))
    accounts.set_password(cd().db, g.user["id"], new)
    user = cd().db.one("SELECT * FROM users WHERE id=?", (g.user["id"],))
    session["sv"] = user["session_version"]   # this device stays signed in, the others are signed out
    flash("Mot de passe modifié. Les autres appareils ont été déconnectés.")
    return redirect(url_for("account.home"))


@bp.get("/export")
@login_required
def export():
    """Everything the site holds about the account, in a file the user can keep (data portability)."""
    rows = cd().db.all("SELECT * FROM jobs WHERE user_id=? ORDER BY created_at", (g.user["id"],))
    data = {
        "compte": {
            "adresse_e-mail": g.user["email"],
            "créé_le": date_fr(g.user["created_at"]),
            "dernière_visite": date_fr(g.user["last_seen_at"]),
            "conserver_les_fichiers_convertis": bool(g.user["keep_files"]),
        },
        "conversions": [
            {
                "fichier": r["src_name"],
                "de": r["src_fmt"],
                "vers": r["target"],
                "taille_du_fichier_envoyé": r["src_size"],
                "date": date_fr(r["created_at"]),
                "fichier_converti": r["out_name"],
                "taille_du_fichier_converti": r["out_size"],
                "fichier_converti_conservé": bool(r["kept"] and r["out_path"]),
            }
            for r in rows
        ],
    }
    body = json.dumps(data, ensure_ascii=False, indent=2)
    return Response(body, mimetype="application/json", headers={"Content-Disposition": 'attachment; filename="mes-donnees.json"'})


@bp.post("/supprimer")
@login_required
def delete():
    check_form()
    if accounts.authenticate(cd().db, g.user["email"], request.form.get("current", "")) is None:
        flash("Mot de passe incorrect : le compte n'a pas été supprimé.", "error")
        return redirect(url_for("account.home"))
    uid = g.user["id"]
    visitor = session.get("v")
    cd().jobs.delete_for_user(uid)
    if visitor:
        cd().jobs.delete_for_visitor(visitor)
    cd().db.run("DELETE FROM users WHERE id=?", (uid,))
    session.clear()
    flash("Votre compte, votre historique et vos fichiers ont été supprimés.")
    return redirect(url_for("pages.home"))


@bp.route("/mot-de-passe-oublie", methods=["GET", "POST"])
def forgot():
    cfg = cd().cfg
    sent = False
    if request.method == "POST":
        check_form()
        if cfg.smtp_ready and cd().limiter.allow("forgot:" + client_ip(), 5, 3600):
            user = cd().db.one("SELECT * FROM users WHERE email=?", (accounts.clean_email(request.form.get("email", "")),))
            if user is not None and cd().limiter.allow(f"forgot:u{user['id']}", 3, 3600):
                token = accounts.start_reset(cd().db, user["id"])
                link = absolute(url_for("account.reset", token=token))
                mailer.send(
                    cfg,
                    user["email"],
                    f"{cfg.SITE_NAME} : choisir un nouveau mot de passe",
                    f"Bonjour,\n\nPour choisir un nouveau mot de passe sur {cfg.SITE_NAME}, ouvrez ce lien (valable une heure) :\n\n{link}\n\n"
                    "Si vous n'êtes pas à l'origine de cette demande, ignorez ce message : votre mot de passe reste inchangé.\n",
                )
        sent = True   # the same answer whether or not an account exists
    return render_template("account/forgot.html", sent=sent, smtp=cfg.smtp_ready)


@bp.route("/reinitialiser/<token>", methods=["GET", "POST"])
def reset(token: str):
    user = accounts.reset_user(cd().db, token)
    error = ""
    if user is None:
        return render_template("account/reset.html", invalid=True, error="", min_password=accounts.MIN_PASSWORD), 400
    if request.method == "POST":
        check_form()
        new = request.form.get("password", "")
        try:
            if new != request.form.get("password2", ""):
                raise accounts.AccountError("Les deux mots de passe ne sont pas identiques.")
            accounts.check_password_rules(new, user["email"])
        except accounts.AccountError as exc:
            error = str(exc)
        else:
            accounts.set_password(cd().db, user["id"], new)
            flash("Mot de passe modifié. Vous pouvez vous connecter.")
            return redirect(url_for("account.login"))
    return render_template("account/reset.html", invalid=False, error=error, min_password=accounts.MIN_PASSWORD), (400 if error else 200)
