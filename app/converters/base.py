"""Shared helpers for the converters: running external tools safely, error type."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
from typing import List, Optional, Sequence

from .pdfdocx import ConversionError  # noqa: F401  (re-exported)

Progress = Optional[callable]


def run(cmd: Sequence[str], timeout: int, cwd: Optional[str] = None, env: Optional[dict] = None) -> subprocess.CompletedProcess:
    """Run an external tool in its own process group and kill the whole group on timeout.

    The group stays in the caller's session: the job runner can then stop everything a
    conversion started (tool, helpers it launched) by killing that session."""
    base_env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "HOME": cwd or tempfile.gettempdir(),
        "OMP_THREAD_LIMIT": os.environ.get("OMP_THREAD_LIMIT", "1"),
        "TESSDATA_PREFIX": os.environ.get("TESSDATA_PREFIX", ""),
    }
    if not base_env["TESSDATA_PREFIX"]:
        base_env.pop("TESSDATA_PREFIX")
    if env:
        base_env.update(env)
    proc = subprocess.Popen(
        list(cmd),
        cwd=cwd,
        env=base_env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        process_group=0,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.communicate()
        raise ConversionError("La conversion a pris trop de temps et a été arrêtée. Essayez avec un fichier plus léger.")
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def have(tool: str) -> bool:
    return shutil.which(tool) is not None


def single_output(out_dir: str, expected_ext: str) -> str:
    """Path of the file a tool just wrote in `out_dir`."""
    files = [f for f in os.listdir(out_dir) if not f.startswith(".")]
    match = [f for f in files if f.lower().endswith(expected_ext.lower())]
    if not match:
        raise ConversionError("La conversion n'a produit aucun fichier : le document est peut-être endommagé ou protégé.")
    match.sort(key=lambda f: os.path.getsize(os.path.join(out_dir, f)), reverse=True)
    return os.path.join(out_dir, match[0])


def fresh_dir(parent: str, prefix: str) -> str:
    return tempfile.mkdtemp(prefix=prefix, dir=parent)
