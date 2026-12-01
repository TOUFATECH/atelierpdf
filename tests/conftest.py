import io
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from app.config import Config  # noqa: E402

AJAX = {"X-Requested-With": "convertirdoc"}


def make_png(color=(31, 63, 163), size=(240, 160)) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def make_docx(text="Bonjour") -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class Site:
    """A running copy of the site on temporary folders, with fast housekeeping."""

    def __init__(self, **settings):
        self.data = tempfile.mkdtemp(prefix="cd-test-data-")
        self.jobs_dir = tempfile.mkdtemp(prefix="cd-test-jobs-")
        base = dict(DATA_DIR=self.data, JOBS_DIR=self.jobs_dir, COOKIE_SECURE=False, JANITOR_SECONDS=0.2, LEAVE_GRACE_SECONDS=1, JOB_WORKERS=2, SECRET_KEY="test-" + "k" * 40)
        base.update(settings)
        self.cfg = Config(**base)
        self.app = create_app(self.cfg)
        self.cd = self.app.extensions["cd"]

    def client(self):
        return self.app.test_client()

    def close(self):
        self.cd.janitor.stop_event.set()
        if self.cd.daemon:
            self.cd.daemon.stop.set()
        time.sleep(0.4)
        shutil.rmtree(self.data, ignore_errors=True)
        shutil.rmtree(self.jobs_dir, ignore_errors=True)

    # ---- helpers
    def upload(self, client, data: bytes, name: str, target: str, expect=201):
        r = client.post("/api/jobs", data={"file": (io.BytesIO(data), name), "target": target}, headers=AJAX, content_type="multipart/form-data")
        assert r.status_code == expect, r.get_data(as_text=True)
        return r.get_json()

    def wait_done(self, client, job_id: str, limit=60.0):
        t = time.time()
        while time.time() - t < limit:
            r = client.get(f"/api/jobs/{job_id}")
            assert r.status_code == 200, r.get_data(as_text=True)
            job = r.get_json()["job"]
            if job["state"] in ("done", "error"):
                return job
            time.sleep(0.15)
        raise AssertionError("conversion did not finish")

    def job_folders(self):
        return sorted(os.listdir(os.path.join(self.jobs_dir, "j")))

    def rows(self, sql="SELECT * FROM jobs", args=()):
        return [dict(r) for r in self.cd.db.all(sql, args)]

    def wait(self, cond, limit=8.0):
        t = time.time()
        while time.time() - t < limit:
            if cond():
                return True
            time.sleep(0.1)
        return False

    def signup(self, client, email="ana@example.org", password="une phrase assez longue"):
        page = client.get("/compte/inscription").get_data(as_text=True)
        token = page.split('name="csrf" value="')[1].split('"')[0]
        r = client.post("/compte/inscription", data={"csrf": token, "email": email, "password": password, "password2": password, "accord": "1"})
        assert r.status_code == 302, r.get_data(as_text=True)[:300]
        return token

    def csrf(self, client, path="/compte"):
        page = client.get(path).get_data(as_text=True)
        return page.split('name="csrf" value="')[1].split('"')[0]


@pytest.fixture(scope="module")
def site():
    s = Site()
    yield s
    s.close()


@pytest.fixture()
def fresh_site():
    made = []

    def factory(**settings):
        s = Site(**settings)
        made.append(s)
        return s

    yield factory
    for s in made:
        s.close()
