"""The job folder shared by the website and the conversion service.

The website never opens a visitor's document: it drops it in a job folder and leaves a
ticket; the conversion service (which can run in a separate container without network
access and without the database) picks tickets up and writes the result back.

    JOBS_DIR/
      incoming/            uploads being received
      queue/<ticket>       waiting          (ticket = "<time>-<job id>")
      running/<ticket>     being converted  (holds the service's process id)
      j/<job id>/
          job.json         what to do       (written by the website)
          in/source.<ext>  the visitor's file, deleted as soon as the conversion ends
          work/            scratch space, deleted as soon as the conversion ends
          out/<file>       the converted file
          status.json      progress and outcome (written by the conversion service)
          cancel           left by the website to stop a running conversion
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import time
from typing import List, Optional

ID_RE = re.compile(r"^[A-Za-z0-9_-]{22,64}$")
FINAL = ("done", "error")


def new_id() -> str:
    return secrets.token_urlsafe(24)


def valid_id(job_id: str) -> bool:
    return bool(ID_RE.match(job_id or ""))


def prepare(jobs_dir: str) -> None:
    for sub in ("incoming", "queue", "running", "j"):
        os.makedirs(os.path.join(jobs_dir, sub), mode=0o700, exist_ok=True)


def job_dir(jobs_dir: str, job_id: str) -> str:
    if not valid_id(job_id):
        raise ValueError("bad job id")
    return os.path.join(jobs_dir, "j", job_id)


def write_json(path: str, obj: dict) -> None:
    tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    os.replace(tmp, path)


def read_json(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def read_status(jobs_dir: str, job_id: str) -> Optional[dict]:
    return read_json(os.path.join(job_dir(jobs_dir, job_id), "status.json"))


def enqueue(jobs_dir: str, job_id: str) -> None:
    ticket = f"{time.time_ns():020d}-{job_id}"
    with open(os.path.join(jobs_dir, "queue", ticket), "w", encoding="ascii"):
        pass


def queue_length(jobs_dir: str) -> int:
    try:
        return len(os.listdir(os.path.join(jobs_dir, "queue")))
    except OSError:
        return 0


def queue_position(jobs_dir: str, job_id: str) -> int:
    """How many tickets are ahead of this job (0 when it is next or already running)."""
    try:
        tickets = sorted(os.listdir(os.path.join(jobs_dir, "queue")))
    except OSError:
        return 0
    for i, t in enumerate(tickets):
        if t.endswith("-" + job_id):
            return i
    return 0


def claim(jobs_dir: str) -> Optional[str]:
    """Take the oldest waiting ticket; safe when several services run side by side."""
    qdir, rdir = os.path.join(jobs_dir, "queue"), os.path.join(jobs_dir, "running")
    try:
        tickets = sorted(os.listdir(qdir))
    except OSError:
        return None
    for ticket in tickets:
        try:
            os.rename(os.path.join(qdir, ticket), os.path.join(rdir, ticket))
        except OSError:
            continue  # taken by another service, or withdrawn
        return ticket
    return None


def ticket_job(ticket: str) -> str:
    return ticket.split("-", 1)[1]


def withdraw(jobs_dir: str, job_id: str) -> None:
    """Remove a job's waiting ticket (the job was deleted before it started)."""
    qdir = os.path.join(jobs_dir, "queue")
    try:
        for t in os.listdir(qdir):
            if t.endswith("-" + job_id):
                try:
                    os.remove(os.path.join(qdir, t))
                except OSError:
                    pass
    except OSError:
        pass


def running_tickets(jobs_dir: str) -> List[str]:
    try:
        return sorted(os.listdir(os.path.join(jobs_dir, "running")))
    except OSError:
        return []


def is_running(jobs_dir: str, job_id: str) -> bool:
    return any(t.endswith("-" + job_id) for t in running_tickets(jobs_dir))


def remove_tree(path: str) -> bool:
    """Delete a folder and report whether it is really gone."""
    shutil.rmtree(path, ignore_errors=True)
    return not os.path.exists(path)
