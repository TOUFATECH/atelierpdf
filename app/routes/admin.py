"""The owner's pages (/gestion): what was sent and converted, visits, accounts, comments to
read, and the advertising and audience-measurement settings. Closed unless ADMIN_PASSWORD is set."""
from __future__ import annotations

import calendar
import datetime as dt
import hmac
import time
from functools import wraps

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for

from .. import journal, reviews, settings
from ..config import AD_SLOTS
from ..formats import FORMATS
from ..security import check_form, client_ip
from ..web import MONTHS, cd

bp = Blueprint("admin", __name__, url_prefix="/gestion")
SESSION_HOURS = 12
DAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
PER_PAGE = 50


@bp.before_request
def _gate():
    if not cd().cfg.ADMIN_PASSWORD:
        abort(404)
    g.no_store = True


def _is_admin() -> bool:
    return time.time() - float(session.get("adm") or 0) < SESSION_HOURS * 3600


def admin_only(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not _is_admin():
            if request.method == "GET":
                return redirect(url_for("admin.home"))
            abort(403)
        if request.method == "POST":
            check_form()
        return view(*args, **kwargs)

    return wrapper


def _day(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except (TypeError, ValueError):
        return dt.date.fromtimestamp(time.time())


def _day_label(d: dt.date) -> str:
    return f"{DAYS[d.weekday()]} {'1er' if d.day == 1 else d.day} {MONTHS[d.month - 1]} {d.year}"


@bp.route("", methods=["GET", "POST"])
def home():
    cfg, db = cd().cfg, cd().db
    if not _is_admin():
        error = ""
        if request.method == "POST":
            check_form()
            if not cd().limiter.allow("admin:" + client_ip(), 5, 900):
                error = "Trop de tentatives. Réessayez dans un quart d'heure."
            elif hmac.compare_digest(request.form.get("password", "").encode(), cfg.ADMIN_PASSWORD.encode()):
                session["adm"] = time.time()
                return redirect(url_for("admin.home"))
            else:
                error = "Mot de passe incorrect."
        return render_template("admin/login.html", error=error), (400 if error else 200)
    today = dt.date.fromtimestamp(time.time())
    row = journal.by_day(db, today.isoformat(), today.isoformat())[0]
    online, signed = cd().visits.online()
    return render_template(
        "admin/home.html",
        tab="accueil",
        today=row,
        today_label=_day_label(today),
        online=online,
        signed=signed,
        files=db.one("SELECT COUNT(*) AS n, COALESCE(SUM(out_size),0) AS size FROM jobs WHERE out_path IS NOT NULL"),
        accounts=db.one("SELECT COUNT(*) AS n FROM users")["n"],
        waiting=len(reviews.pending(db)),
        summary=reviews.summary(db),
        last=journal.page(db, limit=8),
        formats=FORMATS,
    )


@bp.get("/journal")
@admin_only
def journal_page():
    db = cd().db
    day = request.args.get("jour", "")
    if day:
        day = _day(day).isoformat()
    page = max(1, request.args.get("page", 1, type=int))
    total = journal.total(db, day)
    return render_template(
        "admin/journal.html",
        tab="journal",
        rows=journal.page(db, day, (page - 1) * PER_PAGE, PER_PAGE),
        day=day,
        page=page,
        pages=max(1, -(-total // PER_PAGE)),
        total=total,
        formats=FORMATS,
    )


@bp.post("/journal/supprimer-fichier")
@admin_only
def journal_delete_file():
    jobs = cd().jobs
    row = jobs.get(request.form.get("id", ""))
    if row is not None:
        jobs.delete(row)
        cd().db.run("UPDATE journal SET message='Fichier supprimé par l''éditeur du site' WHERE job_id=?", (row["id"],))
        flash("Fichier supprimé du serveur.")
    return redirect(request.form.get("retour") or url_for("admin.journal_page"))


@bp.post("/journal/effacer")
@admin_only
def journal_erase():
    cd().db.run("DELETE FROM journal WHERE id=?", (request.form.get("id", type=int),))
    flash("Ligne effacée du journal.")
    return redirect(request.form.get("retour") or url_for("admin.journal_page"))


@bp.get("/statistiques")
@admin_only
def stats():
    db = cd().db
    view = request.args.get("vue", "jour")
    if view not in ("jour", "semaine", "mois", "annee"):
        view = "jour"
    d = _day(request.args.get("date", ""))
    weeks = []
    if view == "jour":
        rows, title = journal.by_hour(db, d.isoformat()), _day_label(d)
        prev, nxt = d - dt.timedelta(days=1), d + dt.timedelta(days=1)
    elif view == "semaine":
        first = d - dt.timedelta(days=d.weekday())
        rows = journal.by_day(db, first.isoformat(), (first + dt.timedelta(days=6)).isoformat())
        title = f"semaine du {_day_label(first)}"
        prev, nxt = first - dt.timedelta(days=7), first + dt.timedelta(days=7)
    elif view == "mois":
        first = d.replace(day=1)
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        rows = journal.by_day(db, first.isoformat(), last.isoformat())
        title = f"{MONTHS[first.month - 1]} {first.year}"
        prev, nxt = (first - dt.timedelta(days=1)).replace(day=1), last + dt.timedelta(days=1)
        by_key = {r["key"]: r for r in rows}
        for week in calendar.Calendar(firstweekday=0).monthdatescalendar(first.year, first.month):
            weeks.append([{"date": x, "inside": x.month == first.month, "row": by_key.get(x.isoformat())} for x in week])
    else:
        rows, title = journal.by_month(db, d.year), f"année {d.year}"
        prev, nxt = d.replace(year=d.year - 1, month=1, day=1), d.replace(year=d.year + 1, month=1, day=1)
    for r in rows:
        if view in ("semaine", "mois"):
            x = dt.date.fromisoformat(r["key"])
            r["label"], r["link"] = f"{DAYS[x.weekday()][:3]}. {x.day}", url_for("admin.stats", vue="jour", date=r["key"])
        elif view == "annee":
            r["label"], r["link"] = MONTHS[int(r["key"][5:7]) - 1], url_for("admin.stats", vue="mois", date=r["key"] + "-01")
    top = max([r["ok"] + r["bad"] for r in rows] + [1])
    for r in rows:
        r["bar"] = round((r["ok"] + r["bad"]) * 100 / top)
    total = {k: sum(r[k] for r in rows) for k in ("ok", "bad", "views", "visitors", "mobile")}
    return render_template(
        "admin/stats.html",
        tab="statistiques",
        view=view,
        rows=rows,
        total=total,
        title=title,
        date=d.isoformat(),
        prev=prev.isoformat(),
        next=nxt.isoformat(),
        weeks=weeks,
        day_names=[n[:3] for n in DAYS],
        rankings=[("Meilleurs jours", journal.ranking(db, "jour")), ("Meilleures semaines", journal.ranking(db, "semaine")),
                  ("Meilleurs mois", journal.ranking(db, "mois")), ("Meilleures années", journal.ranking(db, "annee"))],
        formats=FORMATS,
        by_format=db.all("SELECT src, target, SUM(n) AS n FROM stats_daily WHERE ok=1 GROUP BY src, target ORDER BY n DESC LIMIT 10"),
    )


@bp.get("/comptes")
@admin_only
def accounts():
    db, cfg = cd().db, cd().cfg
    users = db.all(
        "SELECT u.*, (SELECT COUNT(*) FROM journal j WHERE j.user_id=u.id) AS conversions, "
        "(SELECT COALESCE(SUM(out_size),0) FROM jobs WHERE jobs.user_id=u.id AND kept=1 AND out_path IS NOT NULL) AS used "
        "FROM users u ORDER BY u.created_at DESC LIMIT 500"
    )
    split = db.one("SELECT SUM(CASE WHEN user_id IS NOT NULL THEN 1 ELSE 0 END) AS with_account, SUM(CASE WHEN user_id IS NULL THEN 1 ELSE 0 END) AS without FROM journal")
    return render_template("admin/accounts.html", tab="comptes", users=users, split=split, keep=cfg.JOURNAL_KEEP_DAYS)


@bp.post("/comptes/supprimer")
@admin_only
def account_delete():
    db = cd().db
    uid = request.form.get("id", type=int)
    if uid and db.one("SELECT 1 FROM users WHERE id=?", (uid,)):
        cd().jobs.delete_for_user(uid)
        db.run("DELETE FROM users WHERE id=?", (uid,))
        flash("Compte supprimé avec son historique et ses fichiers.")
    return redirect(url_for("admin.accounts"))


@bp.route("/reglages", methods=["GET", "POST"])
@admin_only
def settings_page():
    cfg, db = cd().cfg, cd().db
    error = ""
    if request.method == "POST":
        values, error = settings.validate(request.form)
        if not error:
            settings.save(db, cfg, values)
            flash("Réglages enregistrés. Ils s'appliquent tout de suite.")
            return redirect(url_for("admin.settings_page"))
    return render_template("admin/settings.html", tab="reglages", error=error, slots=AD_SLOTS, form=request.form if error else None), (400 if error else 200)


@bp.get("/avis")
@admin_only
def reviews_page():
    db = cd().db
    return render_template("admin/reviews.html", tab="avis", waiting=reviews.pending(db), shown=reviews.published(db, 100), summary=reviews.summary(db))


@bp.post("/avis")
@admin_only
def decide():
    review_id = request.form.get("id", type=int)
    if not review_id:
        abort(400)
    publish = request.form.get("action") == "publier"
    reviews.decide(cd().db, review_id, publish=publish)
    flash("Commentaire publié." if publish else "Commentaire refusé : il n'est pas affiché et sa note n'est plus comptée.")
    return redirect(url_for("admin.reviews_page"))


@bp.post("/deconnexion")
def logout():
    check_form()
    session.pop("adm", None)
    return redirect(url_for("pages.home"))
