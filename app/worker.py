"""One conversion, in its own process:  python -m app.worker <job folder>

Runs with a memory ceiling and writes its progress and outcome to status.json. It is
started (and stopped when too slow) by app.daemon."""
from __future__ import annotations

import os
import sys
import time
import traceback

from . import spool

GENERIC = "La conversion a échoué : ce fichier est peut-être endommagé, protégé, ou d'un type particulier."


def _limits(memory_mb: int) -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if memory_mb > 0:
            limit = memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ImportError, ValueError, OSError):
        pass
    try:
        os.nice(5)
    except OSError:
        pass


def main() -> int:
    job_dir = sys.argv[1]
    job = spool.read_json(os.path.join(job_dir, "job.json"))
    if not job:
        return 2
    _limits(int(job.get("memory_mb") or 0))
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    status_path = os.path.join(job_dir, "status.json")
    last = [0.0]

    def progress(p: float, message: str = "") -> None:
        now = time.monotonic()
        if now - last[0] < 0.25:
            return
        last[0] = now
        spool.write_json(status_path, {"state": "running", "progress": round(max(0.0, min(0.99, float(p))), 3), "message": str(message)[:160]})

    spool.write_json(status_path, {"state": "running", "progress": 0.02, "message": "Lecture du document"})
    try:
        from .converters import ConversionError, convert

        work = os.path.join(job_dir, "work")
        os.makedirs(work, exist_ok=True)
        try:
            out = convert(
                os.path.join(job_dir, "in", job["src_file"]),
                job["src_fmt"],
                job["target"],
                work,
                langs=job.get("langs") or "fra+eng",
                max_pages=int(job.get("max_pages") or 200),
                title=job.get("title") or "",
                progress=progress,
            )
        except ConversionError as exc:
            spool.write_json(status_path, {"state": "error", "message": str(exc)})
            return 0
        ext = os.path.splitext(out)[1].lower()
        out_dir = os.path.join(job_dir, "out")
        os.makedirs(out_dir, exist_ok=True)
        final = os.path.join(out_dir, "resultat" + ext)
        os.replace(out, final)
        spool.write_json(status_path, {"state": "done", "file": "resultat" + ext, "size": os.path.getsize(final)})
        return 0
    except MemoryError:
        spool.write_json(status_path, {"state": "error", "message": "Ce document demande trop de mémoire pour être converti ici. Essayez avec moins de pages."})
        return 0
    except Exception as exc:  # a bug or a hostile file: tell the visitor plainly
        # the log gets where it happened, never the error text (it could quote the document)
        frames = traceback.extract_tb(exc.__traceback__)[-3:]
        where = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno}" for f in reversed(frames))
        print(f"{type(exc).__name__} at {where}", file=sys.stderr)
        spool.write_json(status_path, {"state": "error", "message": GENERIC})
        return 1


if __name__ == "__main__":
    sys.exit(main())
