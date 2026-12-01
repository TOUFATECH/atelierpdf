"""The owner's journal: one line per file sent to the site (never the file itself), and the
anonymous counters behind the statistics pages."""
from __future__ import annotations

import re
import time
from typing import Dict, List, Optional

BOT_RE = re.compile(r"bot|crawl|spider|slurp|preview|monitor|curl|wget|python-requests|headless", re.I)


def device_of(user_agent: str) -> str:
    ua = user_agent or ""
    if "iPad" in ua or "Tablet" in ua or ("Android" in ua and "Mobile" not in ua):
        return "tablette"
    if "Mobi" in ua or "iPhone" in ua or "Android" in ua:
        return "mobile"
    return "ordinateur"


def is_bot(user_agent: str) -> bool:
    return not user_agent or bool(BOT_RE.search(user_agent))


def add(db, cfg, *, name: str, src_fmt: str = "", target: str = "", size: int = 0, status: str, message: str = "",
        ip: str = "", device: str = "", user=None, job_id: Optional[str] = None) -> None:
    if not cfg.JOURNAL_ENABLED:
        return
    db.run(
        "INSERT INTO journal(at,job_id,src_name,src_fmt,target,src_size,status,message,ip,device,user_id,email) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (int(time.time()), job_id, name[:160], src_fmt, target, size, status, message[:300], ip if cfg.JOURNAL_IP else "", device,
         user["id"] if user else None, user["email"] if user else ""),
    )


def finish(db, job_id: str, status: str, out_size: Optional[int] = None, message: str = "") -> None:
    db.run("UPDATE journal SET status=?, out_size=?, message=? WHERE job_id=?", (status, out_size, message[:300], job_id))


def count_hour(db, ok: int) -> None:
    db.run(
        "INSERT INTO conv_hourly(day,hour,ok,n) VALUES(date('now','localtime'), CAST(strftime('%H','now','localtime') AS INTEGER), ?, 1) "
        "ON CONFLICT(day,hour,ok) DO UPDATE SET n=n+1",
        (ok,),
    )


def page(db, day: str = "", offset: int = 0, limit: int = 50) -> List:
    """Journal lines, newest first, with whether the converted file still exists."""
    where, args = "", []
    if day:
        where, args = "WHERE date(j.at,'unixepoch','localtime')=?", [day]
    return db.all(
        "SELECT j.*, (SELECT 1 FROM jobs WHERE jobs.id=j.job_id AND jobs.out_path IS NOT NULL) AS has_file, "
        "(SELECT kept FROM jobs WHERE jobs.id=j.job_id) AS kept "
        f"FROM journal j {where} ORDER BY j.at DESC, j.id DESC LIMIT ? OFFSET ?",
        (*args, limit, offset),
    )


def total(db, day: str = "") -> int:
    if day:
        return db.one("SELECT COUNT(*) AS n FROM journal WHERE date(at,'unixepoch','localtime')=?", (day,))["n"]
    return db.one("SELECT COUNT(*) AS n FROM journal")["n"]


def housekeeping(db, cfg) -> None:
    db.run("DELETE FROM journal WHERE at<?", (int(time.time()) - cfg.JOURNAL_KEEP_DAYS * 86400,))
    db.run("DELETE FROM visit_keys WHERE day < date('now','localtime')")
    db.run("DELETE FROM visits WHERE day < date('now','localtime','-1830 days')")
    db.run("DELETE FROM conv_hourly WHERE day < date('now','localtime','-1830 days')")


# ---------------------------------------------------------------------- statistics
def _merge(rows_conv, rows_vis, keys: List[str], labels: Dict[str, str]) -> List[Dict]:
    out = {k: {"key": k, "label": labels.get(k, k), "ok": 0, "bad": 0, "views": 0, "visitors": 0, "mobile": 0} for k in keys}
    for r in rows_conv:
        if r["k"] in out:
            out[r["k"]]["ok" if r["ok"] else "bad"] += r["n"]
    for r in rows_vis:
        if r["k"] in out:
            out[r["k"]]["views"] += r["views"]
            out[r["k"]]["visitors"] += r["visitors"]
            out[r["k"]]["mobile"] += r["mobile"]
    return [out[k] for k in keys]


def by_hour(db, day: str) -> List[Dict]:
    conv = db.all("SELECT printf('%02d',hour) AS k, ok, SUM(n) AS n FROM conv_hourly WHERE day=? GROUP BY hour, ok", (day,))
    vis = db.all("SELECT printf('%02d',hour) AS k, SUM(views) AS views, SUM(visitors) AS visitors, SUM(CASE WHEN device!='ordinateur' THEN visitors ELSE 0 END) AS mobile FROM visits WHERE day=? GROUP BY hour", (day,))
    keys = [f"{h:02d}" for h in range(24)]
    return _merge(conv, vis, keys, {k: f"{int(k)} h" for k in keys})


def by_day(db, first: str, last: str) -> List[Dict]:
    conv = db.all("SELECT day AS k, ok, SUM(n) AS n FROM conv_hourly WHERE day BETWEEN ? AND ? GROUP BY day, ok", (first, last))
    vis = db.all("SELECT day AS k, SUM(views) AS views, SUM(visitors) AS visitors, SUM(CASE WHEN device!='ordinateur' THEN visitors ELSE 0 END) AS mobile FROM visits WHERE day BETWEEN ? AND ? GROUP BY day", (first, last))
    import datetime as dt

    d, end, keys = dt.date.fromisoformat(first), dt.date.fromisoformat(last), []
    while d <= end:
        keys.append(d.isoformat())
        d += dt.timedelta(days=1)
    return _merge(conv, vis, keys, {})


def by_month(db, year: int) -> List[Dict]:
    conv = db.all("SELECT substr(day,1,7) AS k, ok, SUM(n) AS n FROM conv_hourly WHERE day LIKE ? GROUP BY k, ok", (f"{year}-%",))
    vis = db.all("SELECT substr(day,1,7) AS k, SUM(views) AS views, SUM(visitors) AS visitors, SUM(CASE WHEN device!='ordinateur' THEN visitors ELSE 0 END) AS mobile FROM visits WHERE day LIKE ? GROUP BY k", (f"{year}-%",))
    keys = [f"{year}-{m:02d}" for m in range(1, 13)]
    return _merge(conv, vis, keys, {})


def ranking(db, unit: str, limit: int = 5) -> List:
    """Best days, weeks, months or years by number of successful conversions."""
    expr = {"jour": "day", "semaine": "strftime('%Y-S%W', day)", "mois": "substr(day,1,7)", "annee": "substr(day,1,4)"}[unit]
    return db.all(f"SELECT {expr} AS k, SUM(n) AS n FROM conv_hourly WHERE ok=1 GROUP BY k ORDER BY n DESC, k DESC LIMIT ?", (limit,))
