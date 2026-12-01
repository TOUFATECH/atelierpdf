"""Ratings and comments, the owner's pages, the journal, visit counters, settings."""
import os
import time

from conftest import AJAX, make_png

IPHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 Version/17.5 Mobile/15E148 Safari/604.1"}
MOTTO = "Vos données ne nous intéressent pas, c&#39;est votre clientèle qui nous intéresse, votre visite et la notation que vous donnez, le commentaire que vous laissez sur notre site."


def admin(site, password="un mot de passe de gestion"):
    c = site.client()
    token = site.csrf(c, "/gestion")
    assert c.post("/gestion", data={"csrf": token, "password": password}).status_code == 302
    return c


def test_the_owners_sentence_is_shown_word_for_word(site):
    for path in ("/", "/avis", "/confidentialite"):
        assert MOTTO in site.client().get(path).get_data(as_text=True), path


def test_rating_and_comment_then_moderation(fresh_site):
    s = fresh_site(ADMIN_PASSWORD="un mot de passe de gestion")
    c = s.client()
    r = c.post("/api/avis", json={"rating": 5}, headers=AJAX)
    assert r.status_code == 403                                        # only after using the converter
    s.wait_done(c, s.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    assert c.post("/api/avis", json={"rating": 9}, headers=AJAX).status_code == 400
    assert c.post("/api/avis", json={"rating": 4, "comment": "Rapide et fidèle."}).status_code == 403   # not from our page
    r = c.post("/api/avis", json={"rating": 4, "comment": "  Rapide et   fidèle.\x00 "}, headers=AJAX)
    assert r.status_code == 201 and r.get_json() == {"ok": True, "waiting": True}
    assert c.post("/api/avis", json={"rating": 1}, headers=AJAX).status_code == 429      # once a day
    row = dict(s.cd.db.one("SELECT * FROM reviews"))
    assert row["comment"] == "Rapide et fidèle." and row["about"] == "PNG vers JPG" and row["status"] == "pending"
    assert set(row) == {"id", "rating", "comment", "about", "status", "created_at", "decided_at"}   # nothing about the author

    home = c.get("/").get_data(as_text=True)
    assert "1 note" in home and "Rapide et fidèle." not in home          # the rating counts, the comment waits
    a = admin(s)
    assert "Rapide et fidèle." in a.get("/gestion/avis").get_data(as_text=True)
    token = s.csrf(a, "/gestion/avis")
    a.post("/gestion/avis", data={"csrf": token, "id": row["id"], "action": "publier"})
    page = c.get("/avis").get_data(as_text=True)
    assert "Rapide et fidèle." in page and "Comment sont traités les avis" in page
    token = s.csrf(a, "/gestion/avis")
    a.post("/gestion/avis", data={"csrf": token, "id": row["id"], "action": "refuser"})
    assert "Rapide et fidèle." not in c.get("/avis").get_data(as_text=True)
    assert "Aucune note" in c.get("/avis").get_data(as_text=True)        # a refused review no longer counts


def test_unread_comment_is_not_published_after_the_delay(fresh_site):
    from app import reviews

    s = fresh_site(REVIEWS_PUBLISH_DAYS=7)
    reviews.add(s.cd.db, 2, "En retard", "")
    s.cd.db.run("UPDATE reviews SET created_at=?", (int(time.time()) - 8 * 86400,))
    reviews.housekeeping(s.cd.db, s.cfg)
    assert s.cd.db.one("SELECT status FROM reviews")["status"] == "expired"
    assert reviews.published(s.cd.db) == [] and reviews.summary(s.cd.db)["count"] == 1


def test_admin_is_closed_without_password_and_guarded_with_one(fresh_site):
    assert fresh_site().client().get("/gestion").status_code == 404
    s = fresh_site(ADMIN_PASSWORD="un mot de passe de gestion")
    c = s.client()
    for path in ("/gestion/journal", "/gestion/statistiques", "/gestion/comptes", "/gestion/reglages", "/gestion/avis"):
        assert c.get(path).status_code == 302, path
    token = s.csrf(c, "/gestion")
    assert c.post("/gestion", data={"csrf": token, "password": "faux"}).status_code == 400
    assert c.post("/gestion/journal/effacer", data={"csrf": token, "id": 1}).status_code == 403
    a = admin(s)
    for path in ("/gestion", "/gestion/journal", "/gestion/comptes", "/gestion/reglages", "/gestion/avis"):
        r = a.get(path)
        assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store", path
    for view in ("jour", "semaine", "mois", "annee"):
        assert a.get(f"/gestion/statistiques?vue={view}").status_code == 200, view
    assert "Agenda du mois" in a.get("/gestion/statistiques?vue=mois").get_data(as_text=True)


def test_journal_shows_what_was_sent_and_lets_the_owner_delete_files(fresh_site):
    s = fresh_site(ADMIN_PASSWORD="un mot de passe de gestion")
    c = s.client()
    r = c.post("/api/jobs", data={"file": (__import__("io").BytesIO(make_png()), "bulletin de paie.png"), "target": "jpg"}, headers=dict(AJAX, **IPHONE), content_type="multipart/form-data")
    job = s.wait_done(c, r.get_json()["job"]["id"])
    s.upload(c, b"MZ" + b"\x00" * 40, "virus.exe", "pdf", expect=415)
    a = admin(s)
    page = a.get("/gestion/journal").get_data(as_text=True)
    assert "bulletin de paie.png" in page and "127.0.0.1" in page and "mobile" in page and "sans compte" in page
    assert "virus.exe" in page and "Refusée" in page
    assert "/telecharger" not in page                                    # the owner sees names, never the documents
    assert a.get(job["file"]["url"]).status_code == 404

    folder = os.path.join(s.jobs_dir, "j", job["id"])
    assert os.path.isdir(folder)
    token = s.csrf(a, "/gestion/journal")
    a.post("/gestion/journal/supprimer-fichier", data={"csrf": token, "id": job["id"]})
    assert not os.path.exists(folder) and c.get(job["file"]["url"]).status_code == 404
    assert "Fichier supprimé par" in a.get("/gestion/journal").get_data(as_text=True)

    line = s.cd.db.one("SELECT id FROM journal WHERE src_name='virus.exe'")["id"]
    token = s.csrf(a, "/gestion/journal")
    a.post("/gestion/journal/effacer", data={"csrf": token, "id": line})
    assert "virus.exe" not in a.get("/gestion/journal").get_data(as_text=True)
    stats = a.get("/gestion/statistiques?vue=jour").get_data(as_text=True)
    assert "Meilleurs jours" in stats and "PNG vers JPG" in stats


def test_journal_can_leave_addresses_out_and_expires(fresh_site):
    s = fresh_site(JOURNAL_IP=False, JOURNAL_KEEP_DAYS=30)
    c = s.client()
    s.wait_done(c, s.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    assert s.cd.db.one("SELECT ip FROM journal")["ip"] == ""
    s.cd.db.run("UPDATE journal SET at=?", (int(time.time()) - 31 * 86400,))
    s.cd.jobs.sweep()
    assert s.cd.db.one("SELECT COUNT(*) AS n FROM journal")["n"] == 0
    off = fresh_site(JOURNAL_ENABLED=False)
    c = off.client()
    off.wait_done(c, off.upload(c, make_png(), "a.png", "jpg")["job"]["id"])
    assert off.cd.db.one("SELECT COUNT(*) AS n FROM journal")["n"] == 0


def test_confidentiality_page_says_what_is_recorded(fresh_site):
    on = fresh_site().client().get("/confidentialite").get_data(as_text=True)
    assert "Le journal tenu par" in on and "votre adresse IP, le type d" in on and "90 jours" in on
    assert "comptage des visites" in on
    off = fresh_site(JOURNAL_ENABLED=False, VISITS_ENABLED=False).client().get("/confidentialite").get_data(as_text=True)
    assert "Le journal tenu par" not in off and "comptage des visites" not in off
    assert "pas enregistrée dans la base" in off


def test_visits_are_counted_without_cookies(fresh_site):
    s = fresh_site(ADMIN_PASSWORD="un mot de passe de gestion")
    c = s.client()
    for _ in range(3):
        assert c.get("/", headers=IPHONE).headers.get("Set-Cookie") is None
    c.get("/aide", headers={"User-Agent": "Googlebot/2.1 (+http://www.google.com/bot.html)"})
    c.get("/static/css/site.css", headers=IPHONE)
    rows = [dict(r) for r in s.cd.db.all("SELECT * FROM visits")]
    assert len(rows) == 1 and rows[0]["device"] == "mobile" and rows[0]["views"] == 3 and rows[0]["visitors"] == 1
    key = s.cd.db.one("SELECT key FROM visit_keys")["key"]
    assert "127" not in key and len(key) == 24                            # a scrambled fingerprint, not an address
    assert s.cd.visits.online() == (1, 0)
    s.cd.db.run("UPDATE visit_keys SET day='2020-01-01'")
    s.cd.jobs.sweep()
    assert s.cd.db.one("SELECT COUNT(*) AS n FROM visit_keys")["n"] == 0  # erased once the day is over


def test_owner_sets_adsense_and_analytics_from_the_admin_pages(fresh_site):
    s = fresh_site(ADMIN_PASSWORD="un mot de passe de gestion")
    a = admin(s)
    token = s.csrf(a, "/gestion/reglages")
    r = a.post("/gestion/reglages", data={"csrf": token, "ADS_PROVIDER": "adsense", "ADSENSE_CLIENT": "<script>"})
    assert r.status_code == 400 and "ca-pub-" in r.get_data(as_text=True)
    r = a.post("/gestion/reglages", data={"csrf": token, "ADS_PROVIDER": "adsense", "ADSENSE_CLIENT": "ca-pub-1234567890123456", "ADSENSE_SLOT_HAUT": "1111111111", "GA_ID": "g-ab12cd34ef"})
    assert r.status_code == 302
    home = s.client().get("/")
    html = home.get_data(as_text=True)
    assert "adsbygoogle.js?client=ca-pub-1234567890123456" in html and 'data-ad-slot="1111111111"' in html
    assert 'name="google-adsense-account" content="ca-pub-1234567890123456"' in html
    assert 'data-ga="G-AB12CD34EF"' in html and 'data-consent="external"' in html
    assert "pub-1234567890123456" in s.client().get("/ads.txt").get_data(as_text=True)
    assert dict(s.cd.db.one("SELECT value FROM settings WHERE key='GA_ID'"))["value"] == "G-AB12CD34EF"

    # audience measurement alone: the site's own banner asks first, and the page stays locked down
    token = s.csrf(a, "/gestion/reglages")
    a.post("/gestion/reglages", data={"csrf": token, "ADS_PROVIDER": "none", "GA_ID": "G-AB12CD34EF"})
    r = s.client().get("/")
    html = r.get_data(as_text=True)
    assert 'data-consent="builtin"' in html and 'id="consent"' in html and "Google Analytics" in html
    assert "googletagmanager.com" not in html                             # loaded by the script only after agreement
    csp = r.headers["Content-Security-Policy"]
    assert "https://www.googletagmanager.com" in csp and "default-src 'self'" in csp
    assert "Google Analytics" in s.client().get("/cookies").get_data(as_text=True)


def test_owner_sees_accounts_and_can_delete_one(fresh_site):
    s = fresh_site(ADMIN_PASSWORD="un mot de passe de gestion")
    u = s.client()
    s.signup(u, "lea@example.org")
    s.wait_done(u, s.upload(u, make_png(), "a.png", "jpg")["job"]["id"])
    a = admin(s)
    page = a.get("/gestion/comptes").get_data(as_text=True)
    assert "lea@example.org" in page and "1 fichier envoyé par des personnes connectées" in page
    assert "lea@example.org" in a.get("/gestion/journal").get_data(as_text=True)
    token = s.csrf(a, "/gestion/comptes")
    a.post("/gestion/comptes/supprimer", data={"csrf": token, "id": 1})
    assert s.cd.db.all("SELECT * FROM users") == [] and not os.path.exists(os.path.join(s.cfg.files_dir, "1"))
