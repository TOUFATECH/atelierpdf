"""Documents built to make the server read its own files or call internal addresses."""
import base64
import http.server
import os
import threading
import zipfile

import pytest

from app.converters import ConversionError, convert
from app.formats import targets_for

SECRET = "FUITE-LOCALE-ZX81"
NETWORK = b"FUITE-RESEAU-7Q2"


@pytest.fixture()
def trap(tmp_path):
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(NETWORK)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    marker = tmp_path / "secret.txt"
    marker.write_text(SECRET + "-contenu")
    yield {"url": f"http://127.0.0.1:{server.server_address[1]}", "marker": str(marker), "hits": hits}
    server.shutdown()


def _leaks(path: str) -> bool:
    data = open(path, "rb").read()
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            data += b"".join(z.read(n) for n in z.namelist())
    marks = []
    for m in (SECRET.encode(), NETWORK[:12]):
        marks.append(m)
        for pad in (b"", b"x", b"xx"):
            enc = base64.b64encode(pad + m + b"-")
            marks.append(enc[4 if pad else 0:len(enc) - 6])
    return any(m in data for m in marks)


def test_markdown_and_html_cannot_pull_files_or_urls(trap, tmp_path):
    md = tmp_path / "piege.md"
    md.write_text(f"# Titre\n\n![a]({trap['marker']}) ![b]({trap['url']}/md.png)\n\n<img src=\"file://{trap['marker']}\">\n\nFin\n")
    html = tmp_path / "piege.html"
    html.write_text(f"<html><body><h1>Titre</h1><img src='file://{trap['marker']}'><img src='{trap['url']}/html.png'><iframe src='file://{trap['marker']}'></iframe><link rel='stylesheet' href='{trap['url']}/x.css'><p>Fin</p></body></html>")
    for src, fmt in ((md, "md"), (html, "html")):
        for target in targets_for(fmt):
            work = tmp_path / f"w-{fmt}-{target}"
            work.mkdir()
            out = convert(str(src), fmt, target, str(work), title="t")
            assert not _leaks(out), f"{fmt} -> {target}"
    assert trap["hits"] == []


def test_word_document_with_external_links(trap, tmp_path):
    doc = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
<w:p><w:r><w:t>Avant</w:t></w:r></w:p>
<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> INCLUDETEXT "{trap['marker']}" </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>x</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>
<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> INCLUDEPICTURE "{trap['url']}/docx.png" \\d </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>y</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>
</w:body></w:document>'''
    src = tmp_path / "piege.docx"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", doc)
    for target in ("pdf", "odt", "html", "txt"):
        work = tmp_path / f"w-{target}"
        work.mkdir()
        try:
            out = convert(str(src), "docx", target, str(work), title="t")
        except ConversionError:
            continue
        if target == "pdf":
            import subprocess

            text = subprocess.run(["pdftotext", out, "-"], capture_output=True).stdout
            assert SECRET.encode() not in text
        assert not _leaks(out), target
    assert trap["hits"] == []
