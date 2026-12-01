"""Production layout: the website and the conversion service are two separate programs
that only share the job folder (the conversion service has no database and no settings)."""
import os
import subprocess
import sys
import time

from conftest import AJAX, ROOT, Site, make_docx, make_png


def test_site_and_conversion_service_as_two_programs():
    site = Site(EMBEDDED_WORKER=False)
    env = {"PATH": os.environ["PATH"], "JOBS_DIR": site.jobs_dir, "JOB_WORKERS": "2", "JOB_TIMEOUT": "120", "DATA_DIR": "/nonexistent-on-purpose"}
    service = subprocess.Popen([sys.executable, "-m", "app.daemon"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        c = site.client()
        job = site.wait_done(c, site.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
        assert job["state"] == "done" and c.get(job["file"]["url"]).data[:3] == b"\xff\xd8\xff"
        job2 = site.wait_done(c, site.upload(c, make_docx("Deux programmes"), "b.docx", "pdf")["job"]["id"], limit=120)
        assert job2["state"] == "done", job2
        assert sorted(os.listdir(os.path.join(site.jobs_dir, "j", job2["id"]))) == ["out", "status.json"]
        c.delete(f"/api/jobs/{job['id']}", headers=AJAX)
        c.delete(f"/api/jobs/{job2['id']}", headers=AJAX)
        assert site.job_folders() == []
        assert not os.path.exists("/nonexistent-on-purpose")       # the service never touched a data folder
    finally:
        service.terminate()
        service.wait(10)
        site.close()


def test_without_conversion_service_the_visitor_is_told():
    site = Site(EMBEDDED_WORKER=False, QUEUE_TIMEOUT=1)
    try:
        c = site.client()
        job = site.upload(c, make_png(), "a.png", "jpg")["job"]
        assert job["state"] == "queued"
        time.sleep(1.5)
        job = site.wait_done(c, job["id"], limit=10)
        assert job["state"] == "error" and "indisponible" in job["message"]
        assert site.wait(lambda: site.job_folders() == [])           # the upload is not left lying around
    finally:
        site.close()
