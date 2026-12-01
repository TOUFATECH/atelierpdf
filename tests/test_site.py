"""Pages, headers, search-engine files, advertising and consent."""
import os

from app import content


def test_every_public_page_answers(site):
    c = site.client()
    pages = ["/", "/formats", "/aide", "/confidentialite", "/cookies", "/mentions-legales", "/cgu", "/contact", "/compte/connexion", "/compte/inscription"]
    pages += ["/convertir/" + p["slug"] for p in content.LANDINGS]
    for path in pages:
        r = c.get(path)
        assert r.status_code == 200, path
        html = r.get_data(as_text=True)
        assert "<h1" in html and 'rel="canonical"' in html, path
    assert c.get("/convertir/nexiste-pas").status_code == 404
    assert c.get("/api/jobs/x").status_code == 404


def test_each_conversion_page_is_unique(site):
    c = site.client()
    titles, metas = set(), set()
    for p in content.LANDINGS:
        html = c.get("/convertir/" + p["slug"]).get_data(as_text=True)
        titles.add(html.split("<title>")[1].split("</title>")[0])
        metas.add(html.split('name="description" content="')[1].split('"')[0])
        assert len(p["meta"]) <= 180, p["slug"]
    assert len(titles) == len(content.LANDINGS) == len(metas)


def test_security_headers_without_ads(site):
    r = site.client().get("/")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe" not in csp
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    html = r.get_data(as_text=True)
    assert "<script>" not in html and " style=" not in html and "onclick" not in html      # nothing inline for the policy to block
    assert "consent" not in html.split("<body")[1].split(">")[0]                            # no banner: there is nothing to consent to


def test_search_engine_files(site):
    c = site.client()
    robots = c.get("/robots.txt").get_data(as_text=True)
    assert "Disallow: /api/" in robots and "Sitemap:" in robots
    sitemap = c.get("/sitemap.xml").get_data(as_text=True)
    assert sitemap.count("<url>") == 5 + len(content.LANDINGS)
    assert c.get("/ads.txt").status_code == 404
    assert 'name="robots" content="noindex"' in c.get("/compte/connexion").get_data(as_text=True)
    assert 'name="robots" content="noindex"' in c.get("/mentions-legales").get_data(as_text=True)   # while details are missing
    assert "À compléter" in c.get("/mentions-legales").get_data(as_text=True)


def test_legal_details_fill_the_pages(fresh_site):
    s = fresh_site(CONTACT_EMAIL="contact@example.org")
    s.cfg.LEGAL.update(publisher="Ana Martin", address="1 rue des Fleurs, 97600 Mamoudzou", director="Ana Martin", host_name="Hébergeur SA", host_address="2 rue du Port", host_phone="01 02 03 04 05", host_country="en France")
    html = s.client().get("/mentions-legales").get_data(as_text=True)
    assert "Ana Martin" in html and "Hébergeur SA" in html
    assert 'content="noindex"' not in html
    assert "À compléter : nom" not in html


def test_privacy_page_states_the_configured_delays(fresh_site):
    s = fresh_site(ANON_KEEP_MINUTES=45, LEAVE_GRACE_SECONDS=120)
    html = s.client().get("/confidentialite").get_data(as_text=True)
    assert "45 minutes" in html and "2 minutes" in html
    home = s.client().get("/").get_data(as_text=True)
    assert "45 minutes" in home


def test_builtin_consent_gates_advertising(fresh_site):
    s = fresh_site(ADS_PROVIDER="custom")
    os.makedirs(s.cfg.ads_dir, exist_ok=True)
    for name, body in (("head.html", "<script src='https://regie.example/tag.js'></script>"), ("haut.html", "<div id='pub-haut'>annonce</div>")):
        with open(os.path.join(s.cfg.ads_dir, name), "w", encoding="utf-8") as fh:
            fh.write(body)
    c = s.client()
    html = c.get("/").get_data(as_text=True)
    assert 'id="consent"' in html and "Tout refuser" in html and "Tout accepter" in html
    assert "regie.example" not in html and "pub-haut" not in html           # nothing before the choice
    c.set_cookie("cd_consent", "0")
    html = c.get("/").get_data(as_text=True)
    assert "regie.example" not in html and "pub-haut" not in html           # refused
    c.set_cookie("cd_consent", "1")
    html = c.get("/").get_data(as_text=True)
    assert "regie.example" in html and "pub-haut" in html                   # accepted
    assert "pub-haut" not in c.get("/compte/connexion").get_data(as_text=True)   # no advertising on account pages


def test_adsense_mode(fresh_site):
    s = fresh_site(ADS_PROVIDER="adsense", ADSENSE_CLIENT="ca-pub-1234567890123456")
    s.cfg.ADSENSE_SLOTS.update(haut="1111111111", outil="2222222222")
    c = s.client()
    html = c.get("/").get_data(as_text=True)
    assert "adsbygoogle.js?client=ca-pub-1234567890123456" in html
    assert html.count('class="adsbygoogle"') == 2
    assert 'id="consent"' not in html                                       # Google's own certified window asks for consent
    assert c.get("/ads.txt").get_data(as_text=True).strip() == "google.com, pub-1234567890123456, DIRECT, f08c47fec0942fa0"
    assert "script-src" not in c.get("/").headers["Content-Security-Policy"]
