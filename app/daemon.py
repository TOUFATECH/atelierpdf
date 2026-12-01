"""The conversion service:  python -m app.daemon

Takes waiting tickets from the shared job folder, runs each conversion in its own process
(app.worker), stops the ones that take too long or were cancelled, and deletes the visitor's
original file and the scratch space as soon as a conversion ends.

It needs neither the database nor the network: in production it runs in its own container."""
from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Dict, Optional

from . import spool

log = logging.getLogger("convertirdoc.daemon")
APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOO_LONG = "La conversion a pris trop de temps et a été arrêtée. Essayez avec un fichier plus léger ou moins de pages."
CRASHED = "La conversion a échoué : ce fichier est peut-être endommagé, protégé, ou trop lourd pour être traité ici."
RESTARTED = "Le service a redémarré pendant la conversion. Relancez-la."


def kill_session(session_id: int) -> None:
    """Kill every process a conversion started (they all share the worker's session)."""
    for _ in range(3):
        found = False
        try:
            entries = os.listdir("/proc")
        except OSError:
            entries = []
        for entry in entries:
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/stat", "rb") as fh:
                    fields = fh.read().rsplit(b")", 1)[1].split()
                if int(fields[3]) == session_id:
                    os.kill(int(entry), signal.SIGKILL)
                    found = True
            except (OSError, IndexError, ValueError):
                continue
        if not found:
            break
        time.sleep(0.05)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


class Daemon:
    def __init__(self, jobs_dir: str, workers: int = 2, timeout: int = 300):
        self.jobs_dir = jobs_dir
        self.workers = max(1, workers)
        self.timeout = timeout
        self.active: Dict[str, dict] = {}
        spool.prepare(jobs_dir)

    # ------------------------------------------------------------------ start-up
    def recover(self) -> None:
        """Tickets left behind by a service that stopped: fail the job, delete its files."""
        rdir = os.path.join(self.jobs_dir, "running")
        for ticket in spool.running_tickets(self.jobs_dir):
            path = os.path.join(rdir, ticket)
            try:
                with open(path, encoding="ascii") as fh:
                    owner = int((fh.read().strip() or "0").split()[0])
                age = time.time() - os.path.getmtime(path)
            except (OSError, ValueError):
                owner, age = 0, 1e9
            if owner and owner != os.getpid() and _pid_alive(owner) and age < self.timeout + 120:
                continue  # another live service owns it
            self._finish(ticket, None, killed=RESTARTED)

    # ------------------------------------------------------------------ one pass
    def step(self) -> bool:
        did = False
        for ticket, st in list(self.active.items()):
            proc: subprocess.Popen = st["proc"]
            jd = st["job_dir"]
            if proc.poll() is not None:
                self.active.pop(ticket)
                self._finish(ticket, st)
                did = True
            elif not os.path.isdir(jd) or os.path.exists(os.path.join(jd, "cancel")):
                kill_session(proc.pid)
                proc.wait()
                self.active.pop(ticket)
                self._finish(ticket, st, cancelled=True)
                did = True
            elif time.monotonic() - st["started"] > self.timeout:
                kill_session(proc.pid)
                proc.wait()
                self.active.pop(ticket)
                self._finish(ticket, st, killed=TOO_LONG)
                did = True
        while len(self.active) < self.workers:
            ticket = spool.claim(self.jobs_dir)
            if ticket is None:
                break
            did = True
            self._start(ticket)
        return did

    def _start(self, ticket: str) -> None:
        job_id = spool.ticket_job(ticket)
        try:
            jd = spool.job_dir(self.jobs_dir, job_id)
        except ValueError:
            self._drop_ticket(ticket)
            return
        if not os.path.isfile(os.path.join(jd, "job.json")) or os.path.exists(os.path.join(jd, "cancel")):
            self._finish(ticket, {"job_dir": jd, "log": None}, cancelled=True)
            return
        work = os.path.join(jd, "work")
        os.makedirs(work, exist_ok=True)
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "HOME": work,
            "TMPDIR": work,           # nothing of the document is written outside its job folder
            "OMP_THREAD_LIMIT": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
        }
        for keep in ("TESSDATA_PREFIX", "FONTCONFIG_PATH", "FONTCONFIG_FILE"):
            if os.environ.get(keep):
                env[keep] = os.environ[keep]
        log_path = os.path.join(jd, "worker.log")
        try:
            with open(log_path, "wb") as logfile:
                proc = subprocess.Popen(
                    [sys.executable, "-m", "app.worker", jd],
                    cwd=APP_ROOT,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=logfile,
                    start_new_session=True,
                )
        except OSError:
            log.exception("could not start a conversion")
            self._finish(ticket, {"job_dir": jd, "log": log_path}, killed=CRASHED)
            return
        try:
            with open(os.path.join(self.jobs_dir, "running", ticket), "w", encoding="ascii") as fh:
                fh.write(f"{os.getpid()} {proc.pid}")
        except OSError:
            pass
        self.active[ticket] = {"proc": proc, "job_dir": jd, "log": log_path, "started": time.monotonic()}

    def _drop_ticket(self, ticket: str) -> None:
        try:
            os.remove(os.path.join(self.jobs_dir, "running", ticket))
        except OSError:
            pass

    def _finish(self, ticket: str, st: Optional[dict], killed: str = "", cancelled: bool = False) -> None:
        job_id = spool.ticket_job(ticket)
        try:
            jd = st["job_dir"] if st else spool.job_dir(self.jobs_dir, job_id)
        except ValueError:
            self._drop_ticket(ticket)
            return
        log_path = (st or {}).get("log") or os.path.join(jd, "worker.log")
        if cancelled or not os.path.isdir(jd):
            shutil.rmtree(jd, ignore_errors=True)
            self._drop_ticket(ticket)
            return
        status = spool.read_json(os.path.join(jd, "status.json")) or {}
        if killed or status.get("state") not in spool.FINAL:
            shutil.rmtree(os.path.join(jd, "out"), ignore_errors=True)
            try:
                spool.write_json(os.path.join(jd, "status.json"), {"state": "error", "message": killed or CRASHED})
            except OSError:
                pass
            try:
                with open(log_path, "rb") as fh:
                    tail = fh.read()[-300:].decode("utf-8", "replace")
                if tail.strip():
                    log.warning("conversion %s… failed: %s", job_id[:6], tail.strip().replace("\n", " | "))
            except OSError:
                pass
        # the visitor's original and every intermediate file go now, whatever the outcome
        shutil.rmtree(os.path.join(jd, "in"), ignore_errors=True)
        shutil.rmtree(os.path.join(jd, "work"), ignore_errors=True)
        for name in ("worker.log", "job.json"):
            try:
                os.remove(os.path.join(jd, name))
            except OSError:
                pass
        self._drop_ticket(ticket)

    # ------------------------------------------------------------------ loop
    def run_forever(self, stop: Optional[threading.Event] = None) -> None:
        stop = stop or threading.Event()
        self.recover()
        idle = 0
        while not stop.is_set():
            try:
                busy = self.step()
            except Exception:
                log.exception("conversion service error")
                busy = False
            idle = 0 if busy or self.active else min(idle + 1, 10)
            stop.wait(0.05 if busy else (0.15 if self.active else 0.1 + 0.04 * idle))
        for st in self.active.values():
            kill_session(st["proc"].pid)

    def stop_all(self) -> None:
        for st in self.active.values():
            kill_session(st["proc"].pid)


def main() -> int:
    from .config import Config

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = Config()
    os.makedirs(cfg.JOBS_DIR, mode=0o700, exist_ok=True)
    daemon = Daemon(cfg.JOBS_DIR, cfg.JOB_WORKERS, cfg.JOB_TIMEOUT)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    log.info("conversion service ready: %d at a time, %ds each, folder %s", cfg.JOB_WORKERS, cfg.JOB_TIMEOUT, cfg.JOBS_DIR)
    daemon.run_forever(stop)
    return 0


if __name__ == "__main__":
    sys.exit(main())
