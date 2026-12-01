"""Optional accounts: history, 1 GB space, export, deletion."""
import json
import os

from conftest import AJAX, make_png


def test_account_keeps_converted_files_in_history(fresh_site):
    s = fresh_site()
    c = s.client()
    s.signup(c)
    job = s.wait_done(c, s.upload(c, make_png(), "carte.png", "jpg")["job"]["id"])
    assert job["kept"] is True and job["file"]
    row = s.rows()[0]
    assert row["out_path"].startswith(s.cfg.files_dir) and os.path.isfile(row["out_path"])
    assert s.wait(lambda: s.job_folders() == [])                    # nothing left in the temporary folder
    page = c.get("/compte").get_data(as_text=True)
    assert "carte.png" in page and "Télécharger" in page

    # the file follows the account, not the browser
    other = s.client()
    token = s.csrf(other, "/compte/connexion")
    assert other.post("/compte/connexion", data={"csrf": token, "email": "ana@example.org", "password": "une phrase assez longue"}).status_code == 302
    assert other.get(job["file"]["url"]).status_code == 200

    # leaving the site does not delete what the user chose to keep
    c.post("/api/session/fin")
    import time
    time.sleep(s.cfg.LEAVE_GRACE_SECONDS + 1)
    assert os.path.isfile(row["out_path"])

    export = json.loads(c.get("/compte/export").get_data(as_text=True))
    assert export["compte"]["adresse_e-mail"] == "ana@example.org" and export["conversions"][0]["fichier"] == "carte.png"

    token = s.csrf(c)
    assert c.post("/compte/historique/supprimer", data={"csrf": token, "id": job["id"]}).status_code == 302
    assert not os.path.exists(row["out_path"]) and s.rows() == []


def test_wrong_password_and_forms_without_token(fresh_site):
    s = fresh_site()
    c = s.client()
    s.signup(c)
    token = s.csrf(c)
    assert c.post("/compte/deconnexion", data={}).status_code == 400            # no token
    assert c.post("/compte/deconnexion", data={"csrf": token}).status_code == 302
    assert c.get("/compte").status_code == 302                                    # signed out
    token = s.csrf(c, "/compte/connexion")
    r = c.post("/compte/connexion", data={"csrf": token, "email": "ana@example.org", "password": "mauvais mot de passe"})
    assert r.status_code == 400 and "incorrect" in r.get_data(as_text=True)
    r = c.post("/compte/connexion", data={"csrf": token, "email": "personne@example.org", "password": "mauvais mot de passe"})
    assert r.status_code == 400 and "incorrect" in r.get_data(as_text=True)      # same answer: no hint that the account exists


def test_weak_or_duplicate_signup(fresh_site):
    s = fresh_site()
    c = s.client()
    token = s.csrf(c, "/compte/inscription")
    r = c.post("/compte/inscription", data={"csrf": token, "email": "a@example.org", "password": "court", "password2": "court", "accord": "1"})
    assert r.status_code == 400 and "12 caractères" in r.get_data(as_text=True)
    r = c.post("/compte/inscription", data={"csrf": token, "email": "pas-une-adresse", "password": "une phrase assez longue", "password2": "une phrase assez longue", "accord": "1"})
    assert r.status_code == 400
    assert s.cd.db.all("SELECT * FROM users") == []
    s.signup(c, "a@example.org")
    pw_hash = s.cd.db.one("SELECT pw_hash FROM users")["pw_hash"]
    assert "une phrase" not in pw_hash and pw_hash.startswith(("scrypt:", "pbkdf2:"))


def test_full_space_and_keep_setting(fresh_site):
    s = fresh_site(ACCOUNT_QUOTA_MB=0)          # no room at all
    c = s.client()
    s.signup(c)
    job = s.wait_done(c, s.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    assert job["kept"] is False and "espace est plein" in job["message"] and job["expires_in"] is not None

    s2 = fresh_site()
    c2 = s2.client()
    s2.signup(c2)
    token = s2.csrf(c2)
    c2.post("/compte/reglages", data={"csrf": token})                 # box unticked: do not keep files
    job = s2.wait_done(c2, s2.upload(c2, make_png(), "b.png", "jpg")["job"]["id"])
    assert job["kept"] is False and job["expires_in"] is not None
    c2.post("/api/session/fin")
    assert s2.wait(lambda: s2.job_folders() == [], limit=8)             # deleted like a visitor's file
    rows = s2.rows()
    assert len(rows) == 1 and rows[0]["out_path"] is None               # ...but the line stays in the history
    assert "Fichier supprimé" in c2.get("/compte").get_data(as_text=True)


def test_delete_account_removes_everything(fresh_site):
    s = fresh_site()
    c = s.client()
    s.signup(c)
    s.wait_done(c, s.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    user_dir = os.path.join(s.cfg.files_dir, "1")
    assert os.path.isdir(user_dir)
    token = s.csrf(c)
    r = c.post("/compte/supprimer", data={"csrf": token, "current": "mauvais"})
    assert r.status_code == 302 and os.path.isdir(user_dir)             # wrong password: nothing deleted
    token = s.csrf(c)
    c.post("/compte/supprimer", data={"csrf": token, "current": "une phrase assez longue"})
    assert not os.path.exists(user_dir)
    assert s.cd.db.all("SELECT * FROM users") == [] and s.rows() == []
    assert c.get("/compte").status_code == 302


def test_conversions_made_before_signing_up_join_the_account(fresh_site):
    s = fresh_site()
    c = s.client()
    job = s.wait_done(c, s.upload(c, make_png(), "avant.png", "jpg")["job"]["id"])
    s.signup(c)
    row = s.rows()[0]
    assert row["user_id"] == 1 and row["kept"] == 1 and os.path.isfile(row["out_path"])
    assert "avant.png" in c.get("/compte").get_data(as_text=True)
    assert c.get(job["file"]["url"]).status_code == 200


def test_password_change_signs_other_devices_out(fresh_site):
    s = fresh_site()
    a, b = s.client(), s.client()
    s.signup(a)
    token = s.csrf(b, "/compte/connexion")
    b.post("/compte/connexion", data={"csrf": token, "email": "ana@example.org", "password": "une phrase assez longue"})
    assert b.get("/compte").status_code == 200
    token = s.csrf(a)
    a.post("/compte/mot-de-passe", data={"csrf": token, "current": "une phrase assez longue", "password": "une autre phrase bien longue", "password2": "une autre phrase bien longue"})
    assert a.get("/compte").status_code == 200
    assert b.get("/compte").status_code == 302
