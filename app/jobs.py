"""Conversions as the website sees them: accepting a file, following its progress, handing
the result over, and deleting everything on time.

Deletion rules (the public pages describe exactly this):
  * the visitor's original file is deleted by the conversion service as soon as it ends;
  * a converted file not kept in an account is deleted when the visitor asks, shortly after
    the visitor leaves the site, and in any case ANON_KEEP_MINUTES after the conversion;
  * a converted file kept in an account's history is deleted when its owner asks, after
    ACCOUNT_KEEP_DAYS, or with the account.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import time
import unicodedata
from typing import List, NamedTuple, Optional

from . import journal, spool
from .formats import FORMATS, UnknownFormat, detect, targets_for

log = logging.getLogger("convertirdoc.jobs")

UNAVAILABLE = "Le service de conversion est momentanément indisponible. Réessayez dans quelques minutes."
ERROR_ROW_SECONDS = 600


class Owner(NamedTuple):
    user: Optional[object]      # the signed-in account (database row) or None
    visitor: str                # random id of this browser session


class JobError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def safe_stem(filename: str) -> str:
    """The visitor's file name without folder, extension or characters a system could refuse."""
    name = unicodedata.normalize("NFC", filename or "").replace("\\", "/").split("/")[-1]
    stem = os.path.splitext(name)[0] if "." in name.strip(".") else name
    stem = "".join(c for c in stem if c.isprintable() and c not in '<>:"/\\|?*')
    stem = re.sub(r"\s+", " ", stem).strip(" .")
    return stem[:120] or "document"


def display_name(filename: str) -> str:
    name = unicodedata.normalize("NFC", filename or "").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if c.isprintable())
    return name[:160] or "document"


class Jobs:
    def __init__(self, cfg, db, limiter):
        self.cfg = cfg
        self.db = db
        self.limiter = limiter
        spool.prepare(cfg.JOBS_DIR)

    def recover(self) -> None:
        """After a restart: conversions whose files vanished with the temporary folder are failed at once."""
        for row in self.db.all("SELECT * FROM jobs WHERE status IN ('queued','finalising')"):
            if not os.path.isdir(spool.job_dir(self.cfg.JOBS_DIR, row["id"])):
                self.db.run("UPDATE jobs SET status='finalising' WHERE id=?", (row["id"],))
                self._fail(row, "Le service a redémarré pendant la conversion. Relancez-la.")
        for row in self.db.all("SELECT * FROM jobs WHERE status='done' AND kept=0 AND out_path IS NOT NULL"):
            if not os.path.isfile(row["out_path"]):
                self.release(row)

    # ------------------------------------------------------------------ creating
    def create(self, upload_path: str, filename: str, target: str, lang: str, owner: Owner, ip: str, device: str = "") -> dict:
        cfg = self.cfg
        size = os.path.getsize(upload_path)
        if size == 0:
            raise JobError("Ce fichier est vide.")
        if size > cfg.max_file_bytes:
            raise JobError(f"Ce fichier dépasse la taille maximale de {cfg.MAX_FILE_MB} Mo.", 413)
        try:
            src_fmt = detect(upload_path, filename)
        except UnknownFormat as exc:
            raise JobError(str(exc), 415)
        if target not in targets_for(src_fmt):
            raise JobError(f"Un fichier {FORMATS[src_fmt].label} ne peut pas être converti dans ce format.", 400)

        active = self.db.one(
            "SELECT COUNT(*) AS n FROM jobs WHERE status='queued' AND (visitor=? OR (user_id IS NOT NULL AND user_id=?))",
            (owner.visitor, owner.user["id"] if owner.user else None),
        )["n"]
        if active >= cfg.VISITOR_MAX_ACTIVE:
            raise JobError("Plusieurs conversions sont déjà en cours. Attendez qu'elles se terminent.", 429)
        if spool.queue_length(cfg.JOBS_DIR) >= cfg.QUEUE_MAX:
            raise JobError("Le service est très demandé en ce moment. Réessayez dans une minute.", 503)
        if not self.limiter.allow("jobs:" + ip, cfg.RATE_JOBS_PER_HOUR, 3600):
            raise JobError("Trop de conversions depuis cette connexion. Réessayez dans un moment.", 429)
        who = f"vol:u{owner.user['id']}" if owner.user else "vol:v" + owner.visitor
        if cfg.VISITOR_DAILY_MB and not self.limiter.allow(who, cfg.VISITOR_DAILY_MB * 1024 * 1024, 86400, cost=size):
            raise JobError(f"La limite de {cfg.VISITOR_DAILY_MB} Mo de fichiers par 24 heures est atteinte.", 429)
        try:
            free = shutil.disk_usage(cfg.JOBS_DIR).free
        except OSError:
            free = 0
        if free < size * 4 + 64 * 1024 * 1024:
            raise JobError("Le service est très demandé en ce moment. Réessayez dans une minute.", 503)

        langs = next((c["langs"] for c in cfg.ocr_languages() if c["code"] == lang), "fra+eng")
        job_id = spool.new_id()
        jd = spool.job_dir(cfg.JOBS_DIR, job_id)
        ext = FORMATS[src_fmt].exts[0]
        os.makedirs(os.path.join(jd, "in"), mode=0o700)
        os.replace(upload_path, os.path.join(jd, "in", "source" + ext))
        now = int(time.time())
        self.db.run(
            "INSERT INTO jobs(id,user_id,visitor,src_name,src_fmt,src_size,target,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (job_id, owner.user["id"] if owner.user else None, owner.visitor, display_name(filename), src_fmt, size, target, "queued", now),
        )
        spool.write_json(
            os.path.join(jd, "job.json"),
            {
                "id": job_id,
                "src_file": "source" + ext,
                "src_fmt": src_fmt,
                "target": target,
                "langs": langs,
                "max_pages": cfg.MAX_PAGES,
                "memory_mb": cfg.JOB_MEMORY_MB,
                "title": safe_stem(filename),
            },
        )
        spool.enqueue(cfg.JOBS_DIR, job_id)
        journal.add(self.db, cfg, name=display_name(filename), src_fmt=src_fmt, target=target, size=size, status="queued",
                    ip=ip, device=device, user=owner.user, job_id=job_id)
        return self.view(self.get(job_id))

    # ------------------------------------------------------------------ reading
    def get(self, job_id: str):
        if not spool.valid_id(job_id):
            return None
        return self.db.one("SELECT * FROM jobs WHERE id=?", (job_id,))

    def owned(self, job_id: str, owner: Owner):
        row = self.get(job_id)
        if row is None:
            return None
        if row["user_id"] is not None:
            return row if owner.user is not None and owner.user["id"] == row["user_id"] else None
        return row if owner.visitor and row["visitor"] == owner.visitor else None

    def live_for_visitor(self, visitor: str) -> List[dict]:
        if not visitor:
            return []
        rows = self.db.all("SELECT * FROM jobs WHERE visitor=? ORDER BY created_at", (visitor,))
        return [self.view(r) for r in rows]

    def history(self, user_id: int) -> List[dict]:
        rows = self.db.all("SELECT * FROM jobs WHERE user_id=? AND status IN ('done','queued','finalising') ORDER BY created_at DESC LIMIT 500", (user_id,))
        return [self.view(r) for r in rows]

    def usage(self, user_id: int) -> int:
        return self.db.one("SELECT COALESCE(SUM(out_size),0) AS n FROM jobs WHERE user_id=? AND kept=1 AND file_deleted_at IS NULL", (user_id,))["n"]

    def view(self, row) -> dict:
        """What the page needs to show about a conversion (refreshed from the conversion service)."""
        row, live = self._sync(row)
        now = int(time.time())
        fmt = FORMATS[row["target"]]
        out = {
            "id": row["id"],
            "name": row["src_name"],
            "source": row["src_fmt"],
            "source_label": FORMATS[row["src_fmt"]].label,
            "target": row["target"],
            "target_label": fmt.label,
            "state": {"queued": "queued", "finalising": "running", "done": "done", "error": "error"}[row["status"]],
            "progress": 0.0,
            "message": row["message"],
            "created_at": row["created_at"],
            "kept": bool(row["kept"]),
            "file": None,
            "expires_in": None,
        }
        if row["status"] == "queued":
            if live and live.get("state") == "running":
                out.update(state="running", progress=float(live.get("progress") or 0), message=str(live.get("message") or ""))
            else:
                ahead = spool.queue_position(self.cfg.JOBS_DIR, row["id"])
                out["message"] = f"En attente : {ahead} conversion{'s' if ahead > 1 else ''} avant la vôtre" if ahead else "En attente"
        elif row["status"] == "finalising":
            out.update(progress=0.99, message="Finalisation")
        elif row["status"] == "done":
            out["progress"] = 1.0
            if row["out_path"] and row["file_deleted_at"] is None:
                out["file"] = {"name": row["out_name"], "size": row["out_size"], "url": f"/api/jobs/{row['id']}/telecharger"}
                if row["expires_at"]:
                    out["expires_in"] = max(0, row["expires_at"] - now)
            else:
                out["message"] = "Fichier supprimé"
        return out

    # ------------------------------------------------------------------ following a conversion
    def _sync(self, row):
        """Bring the row up to date with what the conversion service wrote."""
        if row["status"] != "queued":
            return row, None
        cfg = self.cfg
        live = spool.read_status(cfg.JOBS_DIR, row["id"])
        if live and live.get("state") in spool.FINAL and not spool.is_running(cfg.JOBS_DIR, row["id"]):
            if self.db.run("UPDATE jobs SET status='finalising' WHERE id=? AND status='queued'", (row["id"],)) == 1:
                try:
                    self._finalise(row, live)
                except Exception:
                    log.exception("could not finalise a conversion")
                    self._fail(row, UNAVAILABLE)
            return self.get(row["id"]) or row, None
        if not live and time.time() - row["created_at"] > cfg.QUEUE_TIMEOUT:
            if self.db.run("UPDATE jobs SET status='finalising' WHERE id=? AND status='queued'", (row["id"],)) == 1:
                spool.withdraw(cfg.JOBS_DIR, row["id"])
                self._fail(row, UNAVAILABLE)
            return self.get(row["id"]) or row, None
        return row, live

    def _fail(self, row, message: str) -> None:
        now = int(time.time())
        self._remove_job_dir(row["id"])
        self.db.run(
            "UPDATE jobs SET status='error', message=?, finished_at=?, expires_at=?, kept=0 WHERE id=?",
            (message[:300], now, now + ERROR_ROW_SECONDS, row["id"]),
        )
        self._count(row, ok=0)
        journal.finish(self.db, row["id"], "error", None, message)

    def _finalise(self, row, live: dict) -> None:
        cfg = self.cfg
        if live.get("state") != "done":
            self._fail(row, str(live.get("message") or UNAVAILABLE))
            return
        jd = spool.job_dir(cfg.JOBS_DIR, row["id"])
        name = os.path.basename(str(live.get("file") or ""))
        path = os.path.join(jd, "out", name)
        if not name or not os.path.isfile(path):
            self._fail(row, UNAVAILABLE)
            return
        size = os.path.getsize(path)
        ext = os.path.splitext(name)[1].lower()
        stem = safe_stem(row["src_name"])
        if ext == ".zip":
            out_name = f"{stem}-{row['target']}.zip"
        elif row["target"] == "pdfocr":
            out_name = f"{stem}-texte.pdf"
        else:
            out_name = stem + ext
        now = int(time.time())
        user = self.db.one("SELECT * FROM users WHERE id=?", (row["user_id"],)) if row["user_id"] else None
        if user is not None and user["keep_files"] and self.usage(user["id"]) + size <= cfg.quota_bytes:
            dest_dir = os.path.join(cfg.files_dir, str(user["id"]), row["id"])
            os.makedirs(dest_dir, mode=0o700, exist_ok=True)
            dest = os.path.join(dest_dir, "resultat" + ext)
            shutil.move(path, dest)
            self._remove_job_dir(row["id"])
            expires = now + cfg.ACCOUNT_KEEP_DAYS * 86400 if cfg.ACCOUNT_KEEP_DAYS else None
            self.db.run(
                "UPDATE jobs SET status='done', message='', out_name=?, out_size=?, out_path=?, kept=1, visitor=NULL, finished_at=?, expires_at=? WHERE id=?",
                (out_name, size, dest, now, expires, row["id"]),
            )
        else:
            message = ""
            if user is not None and user["keep_files"]:
                message = "Votre espace est plein : ce fichier n'est pas conservé dans votre historique."
            self.db.run(
                "UPDATE jobs SET status='done', message=?, out_name=?, out_size=?, out_path=?, kept=0, finished_at=?, expires_at=? WHERE id=?",
                (message, out_name, size, path, now, now + cfg.ANON_KEEP_MINUTES * 60, row["id"]),
            )
        self._count(row, ok=1)
        journal.finish(self.db, row["id"], "done", size)

    def _count(self, row, ok: int) -> None:
        """Anonymous daily counters (how many conversions of each kind), for the site's owner."""
        try:
            self.db.run(
                "INSERT INTO stats_daily(day,src,target,ok,n) VALUES(date('now'),?,?,?,1) "
                "ON CONFLICT(day,src,target,ok) DO UPDATE SET n=n+1",
                (row["src_fmt"], row["target"], ok),
            )
            journal.count_hour(self.db, ok)
        except Exception:
            pass

    # ------------------------------------------------------------------ deleting
    def _remove_job_dir(self, job_id: str) -> None:
        cfg = self.cfg
        jd = spool.job_dir(cfg.JOBS_DIR, job_id)
        spool.withdraw(cfg.JOBS_DIR, job_id)
        if spool.is_running(cfg.JOBS_DIR, job_id):
            try:  # the conversion service stops the conversion and deletes the folder
                with open(os.path.join(jd, "cancel"), "w", encoding="ascii"):
                    pass
            except OSError:
                pass
            return
        spool.remove_tree(jd)

    def _remove_kept_file(self, row) -> None:
        if row["kept"] and row["out_path"]:
            folder = os.path.dirname(row["out_path"])
            if os.path.commonpath([folder, self.cfg.files_dir]) == self.cfg.files_dir:
                spool.remove_tree(folder)

    def delete(self, row) -> None:
        """Delete a conversion completely: files first, then its line."""
        self._remove_job_dir(row["id"])
        self._remove_kept_file(row)
        self.db.run("DELETE FROM jobs WHERE id=?", (row["id"],))

    def release(self, row) -> None:
        """Delete a converted file that was not kept. Without an account its line goes too;
        with an account the line stays in the history, marked as deleted."""
        if row["user_id"] is None or row["status"] != "done":
            self.delete(row)
            return
        self._remove_job_dir(row["id"])
        self.db.run(
            "UPDATE jobs SET out_path=NULL, file_deleted_at=?, expires_at=NULL, visitor=NULL WHERE id=?",
            (int(time.time()), row["id"]),
        )

    def delete_for_visitor(self, visitor: str) -> int:
        n = 0
        for row in self.db.all("SELECT * FROM jobs WHERE visitor=? AND kept=0", (visitor,)):
            self.release(row)
            n += 1
        return n

    def delete_for_user(self, user_id: int) -> None:
        for row in self.db.all("SELECT * FROM jobs WHERE user_id=?", (user_id,)):
            self.delete(row)
        spool.remove_tree(os.path.join(self.cfg.files_dir, str(user_id)))

    # ------------------------------------------------------------------ leaving the site
    def end_visit(self, visitor: str) -> None:
        if visitor:
            self.db.run("INSERT OR REPLACE INTO pending_ends(visitor,due_at) VALUES(?,?)", (visitor, int(time.time()) + self.cfg.LEAVE_GRACE_SECONDS))

    def still_here(self, visitor: str) -> None:
        if visitor:
            self.db.run("DELETE FROM pending_ends WHERE visitor=?", (visitor,))

    # ------------------------------------------------------------------ accounts
    def adopt(self, visitor: str, user) -> None:
        """Conversions made just before signing in join the account (and its history when there is room)."""
        if not visitor:
            return
        for row in self.db.all("SELECT * FROM jobs WHERE visitor=? AND user_id IS NULL", (visitor,)):
            self.db.run("UPDATE jobs SET user_id=? WHERE id=?", (user["id"], row["id"]))
            row = self.get(row["id"])
            if row["status"] != "done" or not row["out_path"] or not user["keep_files"]:
                continue
            if self.usage(user["id"]) + (row["out_size"] or 0) > self.cfg.quota_bytes or not os.path.isfile(row["out_path"]):
                continue
            ext = os.path.splitext(row["out_path"])[1]
            dest_dir = os.path.join(self.cfg.files_dir, str(user["id"]), row["id"])
            os.makedirs(dest_dir, mode=0o700, exist_ok=True)
            dest = os.path.join(dest_dir, "resultat" + ext)
            shutil.move(row["out_path"], dest)
            self._remove_job_dir(row["id"])
            now = int(time.time())
            expires = now + self.cfg.ACCOUNT_KEEP_DAYS * 86400 if self.cfg.ACCOUNT_KEEP_DAYS else None
            self.db.run("UPDATE jobs SET out_path=?, kept=1, visitor=NULL, expires_at=?, message='' WHERE id=?", (dest, expires, row["id"]))

    # ------------------------------------------------------------------ housekeeping
    def tick(self) -> None:
        """Every few seconds: finish what nobody is watching, delete what is due."""
        now = int(time.time())
        for row in self.db.all("SELECT * FROM jobs WHERE status='queued'"):
            self._sync(row)
        for row in self.db.all("SELECT * FROM jobs WHERE status='finalising' AND created_at < ?", (now - self.cfg.JOB_TIMEOUT - 180,)):
            self._fail(row, UNAVAILABLE)
        for pend in self.db.all("SELECT visitor FROM pending_ends WHERE due_at<=?", (now,)):
            self.delete_for_visitor(pend["visitor"])
            self.db.run("DELETE FROM pending_ends WHERE visitor=? AND due_at<=?", (pend["visitor"], now))
        for row in self.db.all("SELECT * FROM jobs WHERE expires_at IS NOT NULL AND expires_at<=? AND status IN ('done','error')", (now,)):
            if row["kept"]:
                self._remove_kept_file(row)
                self.db.run("UPDATE jobs SET out_path=NULL, file_deleted_at=?, expires_at=NULL WHERE id=?", (now, row["id"]))
            else:
                self.release(row)

    def sweep(self) -> None:
        """Every few minutes: remove anything that has no line in the database any more."""
        cfg = self.cfg
        now = time.time()
        root = os.path.join(cfg.JOBS_DIR, "j")
        for name in _listdir(root):
            path = os.path.join(root, name)
            if now - _mtime(path) < 180:
                continue
            if not spool.valid_id(name) or self.get(name) is None:
                if spool.valid_id(name) and spool.is_running(cfg.JOBS_DIR, name):
                    try:
                        open(os.path.join(path, "cancel"), "w").close()
                    except OSError:
                        pass
                else:
                    spool.remove_tree(path)
        incoming = os.path.join(cfg.JOBS_DIR, "incoming")
        for name in _listdir(incoming):
            path = os.path.join(incoming, name)
            if now - _mtime(path) > 3600:
                try:
                    os.remove(path)
                except OSError:
                    pass
        for uid in _listdir(cfg.files_dir):
            udir = os.path.join(cfg.files_dir, uid)
            known = uid.isdigit() and self.db.one("SELECT 1 FROM users WHERE id=?", (int(uid),)) is not None
            if not known:
                spool.remove_tree(udir)
                continue
            for name in _listdir(udir):
                row = self.get(name)
                if (row is None or not row["kept"] or row["out_path"] is None) and now - _mtime(os.path.join(udir, name)) > 180:
                    spool.remove_tree(os.path.join(udir, name))
        if cfg.ACCOUNT_HISTORY_DAYS:
            self.db.run("DELETE FROM jobs WHERE user_id IS NOT NULL AND out_path IS NULL AND status='done' AND created_at<?", (int(now) - cfg.ACCOUNT_HISTORY_DAYS * 86400,))
        if cfg.ACCOUNT_INACTIVE_DAYS:
            for user in self.db.all("SELECT id FROM users WHERE last_seen_at<?", (int(now) - cfg.ACCOUNT_INACTIVE_DAYS * 86400,)):
                self.delete_for_user(user["id"])
                self.db.run("DELETE FROM users WHERE id=?", (user["id"],))
        self.db.run("DELETE FROM password_resets WHERE expires_at<?", (int(now),))
        self.db.run("DELETE FROM stats_daily WHERE day < date('now','-1830 days')")
        self.limiter.prune()
        from . import reviews

        reviews.housekeeping(self.db, cfg)
        journal.housekeeping(self.db, cfg)


def _listdir(path: str) -> List[str]:
    try:
        return os.listdir(path)
    except OSError:
        return []


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


class Janitor(threading.Thread):
    """Background housekeeping of the website process."""

    def __init__(self, jobs: Jobs, every: float = 5.0, sweep_every: float = 300.0):
        super().__init__(daemon=True, name="janitor")
        self.jobs = jobs
        self.every = every
        self.sweep_every = sweep_every
        self.stop_event = threading.Event()

    def run(self) -> None:
        last_sweep = 0.0
        while not self.stop_event.is_set():
            try:
                self.jobs.tick()
                if time.monotonic() - last_sweep > self.sweep_every:
                    last_sweep = time.monotonic()
                    self.jobs.sweep()
            except Exception:
                log.exception("housekeeping error")
            self.stop_event.wait(self.every)
