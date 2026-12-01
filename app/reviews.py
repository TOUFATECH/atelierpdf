"""Ratings and comments left by visitors.

Nothing identifies the author: a rating, an optional comment, the kind of conversion and a
date. A rating counts at once; a comment is shown only after the site's owner has read it."""
from __future__ import annotations

import re
import time
from typing import Dict, List

MAX_COMMENT = 600


def clean_comment(text: str) -> str:
    text = "".join(c for c in (text or "") if c.isprintable() or c in "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text).strip()
    return text[:MAX_COMMENT]


def add(db, rating: int, comment: str, about: str) -> bool:
    """Store a review; returns True when its comment waits to be read."""
    now = int(time.time())
    comment = clean_comment(comment)
    pending = bool(comment)
    db.run(
        "INSERT INTO reviews(rating,comment,about,status,created_at,decided_at) VALUES(?,?,?,?,?,?)",
        (rating, comment, about[:60], "pending" if pending else "published", now, None if pending else now),
    )
    return pending


def summary(db) -> Dict:
    """Average over every rating received, except those of refused reviews."""
    row = db.one("SELECT COUNT(*) AS n, AVG(rating) AS avg FROM reviews WHERE status!='rejected'")
    n = row["n"] or 0
    avg = round(row["avg"], 1) if n else 0.0
    return {"count": n, "average": avg, "label": str(avg).replace(".", ","), "percent": round(avg * 20)}


def published(db, limit: int = 50) -> List:
    return db.all("SELECT * FROM reviews WHERE status='published' AND comment!='' ORDER BY decided_at DESC, id DESC LIMIT ?", (limit,))


def pending(db) -> List:
    return db.all("SELECT * FROM reviews WHERE status='pending' ORDER BY created_at")


def decide(db, review_id: int, publish: bool) -> None:
    db.run("UPDATE reviews SET status=?, decided_at=? WHERE id=?", ("published" if publish else "rejected", int(time.time()), review_id))


def housekeeping(db, cfg) -> None:
    now = int(time.time())
    # a comment nobody read in time is not published; its rating still counts
    db.run("UPDATE reviews SET status='expired', decided_at=? WHERE status='pending' AND created_at<?", (now, now - cfg.REVIEWS_PUBLISH_DAYS * 86400))
    db.run("DELETE FROM reviews WHERE created_at<?", (now - cfg.REVIEWS_KEEP_DAYS * 86400,))
