"""The path of a file through the site, and the promise that it is deleted on time."""
import io
import os
import time

from conftest import AJAX, make_docx, make_png


def test_convert_download_delete(site):
    c = site.client()
    assert c.get("/").headers.get("Set-Cookie") is None           # no cookie before the tool is used
    job = site.upload(c, make_png(), "photo de vacances.png", "jpg")["job"]
    job = site.wait_done(c, job["id"])
    assert job["state"] == "done" and job["file"]["name"] == "photo de vacances.jpg"
    assert job["kept"] is False and 0 < job["expires_in"] <= site.cfg.ANON_KEEP_MINUTES * 60

    folder = os.path.join(site.jobs_dir, "j", job["id"])
    assert sorted(os.listdir(folder)) == ["out", "status.json"]     # the original is already gone
    assert os.listdir(os.path.join(site.jobs_dir, "incoming")) == []

    r = c.get(job["file"]["url"])
    assert r.status_code == 200 and r.data[:3] == b"\xff\xd8\xff"
    assert "attachment" in r.headers["Content-Disposition"]
    assert r.headers["Cache-Control"] == "no-store"
    assert "sandbox" in r.headers["Content-Security-Policy"]

    assert c.delete(f"/api/jobs/{job['id']}", headers=AJAX).get_json() == {"deleted": True}
    assert not os.path.exists(folder)
    assert site.rows("SELECT * FROM jobs WHERE id=?", (job["id"],)) == []
    assert c.get(f"/api/jobs/{job['id']}").status_code == 404
    assert c.get(job["file"]["url"]).status_code == 404


def test_office_conversion_runs(site):
    c = site.client()
    job = site.upload(c, make_docx("Texte d'essai"), "lettre.docx", "pdf")["job"]
    job = site.wait_done(c, job["id"], limit=120)
    assert job["state"] == "done", job
    assert c.get(job["file"]["url"]).data.startswith(b"%PDF")
    c.delete(f"/api/jobs/{job['id']}", headers=AJAX)


def test_only_the_same_browser_can_reach_a_file(site):
    mine, other = site.client(), site.client()
    job = site.wait_done(mine, site.upload(mine, make_png(), "a.png", "jpg")["job"]["id"])
    assert other.get(f"/api/jobs/{job['id']}").status_code == 404
    assert other.get(job["file"]["url"]).status_code == 404
    other.delete(f"/api/jobs/{job['id']}", headers=AJAX)
    assert mine.get(job["file"]["url"]).status_code == 200            # still there: the stranger deleted nothing
    assert other.get("/api/jobs").get_json() == {"jobs": []}
    assert [j["id"] for j in mine.get("/api/jobs").get_json()["jobs"]] == [job["id"]]
    mine.delete(f"/api/jobs/{job['id']}", headers=AJAX)


def test_requests_from_other_sites_are_refused(site):
    c = site.client()
    data = {"file": (io.BytesIO(make_png()), "a.png"), "target": "jpg"}
    assert c.post("/api/jobs", data=data, content_type="multipart/form-data").status_code == 403
    data = {"file": (io.BytesIO(make_png()), "a.png"), "target": "jpg"}
    r = c.post("/api/jobs", data=data, content_type="multipart/form-data", headers=dict(AJAX, Origin="https://ailleurs.example"))
    assert r.status_code == 403
    assert site.job_folders() == [] and os.listdir(os.path.join(site.jobs_dir, "incoming")) == []


def test_bad_uploads_leave_nothing_behind(site):
    c = site.client()
    assert "ne correspond pas" in site.upload(c, make_docx(), "faux.pdf", "docx", expect=415)["error"]
    assert "vide" in site.upload(c, b"", "vide.png", "jpg", expect=400)["error"]
    assert site.upload(c, make_png(), "a.png", "xlsx", expect=400)["error"]            # impossible conversion
    assert site.upload(c, make_png(), "a.png", "inconnu", expect=400)["error"]
    assert site.upload(c, b"MZ" + b"\x00" * 64, "virus.exe", "pdf", expect=415)["error"]
    assert site.job_folders() == [] and os.listdir(os.path.join(site.jobs_dir, "incoming")) == []


def test_file_is_deleted_when_its_time_is_up(site):
    c = site.client()
    job = site.wait_done(c, site.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    folder = os.path.join(site.jobs_dir, "j", job["id"])
    assert os.path.isdir(folder)
    site.cd.db.run("UPDATE jobs SET expires_at=? WHERE id=?", (int(time.time()) - 1, job["id"]))   # pretend 30 minutes passed
    assert site.wait(lambda: not os.path.exists(folder))
    assert site.wait(lambda: site.rows("SELECT * FROM jobs WHERE id=?", (job["id"],)) == [])
    assert c.get(job["file"]["url"]).status_code == 404


def test_leaving_the_site_deletes_files_and_staying_keeps_them(site):
    c = site.client()
    job = site.wait_done(c, site.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    folder = os.path.join(site.jobs_dir, "j", job["id"])

    assert c.post("/api/session/fin").status_code == 204          # the browser says the visitor is leaving
    c.post("/api/session/ping", headers=AJAX)                       # ...but the visitor is back at once
    time.sleep(site.cfg.LEAVE_GRACE_SECONDS + 1.0)
    assert os.path.isdir(folder)

    assert c.post("/api/session/fin").status_code == 204          # this time the visitor really leaves
    assert site.wait(lambda: not os.path.exists(folder), limit=site.cfg.LEAVE_GRACE_SECONDS + 5)
    assert site.rows("SELECT * FROM jobs WHERE id=?", (job["id"],)) == []


def test_a_failed_conversion_also_deletes_the_original(site):
    c = site.client()
    job = site.upload(c, b"%PDF-1.4\nceci n'est pas un vrai PDF", "abime.pdf", "docx")["job"]
    job = site.wait_done(c, job["id"])
    assert job["state"] == "error" and job["message"]
    assert site.wait(lambda: job["id"] not in site.job_folders())


def test_limits(fresh_site):
    s = fresh_site(VISITOR_DAILY_MB=1, MAX_FILE_MB=1)
    c = s.client()
    big = make_png(size=(1200, 1200)) + os.urandom(700_000)
    s.upload(c, big, "a.png", "jpg")
    assert "24 heures" in s.upload(c, big, "b.png", "jpg", expect=429)["error"]       # daily volume reached
    r = c.post("/api/jobs", data={"file": (io.BytesIO(b"x" * 3_500_000), "c.png"), "target": "jpg"}, headers=AJAX, content_type="multipart/form-data")
    assert r.status_code == 413 and "taille maximale" in r.get_json()["error"]
