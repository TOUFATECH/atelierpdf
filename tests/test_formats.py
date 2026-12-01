import io
import zipfile

import pytest

from app.formats import FORMATS, UnknownFormat, detect, targets_for
from conftest import make_docx, make_png


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return str(p)


def test_detects_by_content(tmp_path):
    assert detect(_write(tmp_path, "a.png", make_png()), "a.png") == "png"
    assert detect(_write(tmp_path, "a.docx", make_docx()), "a.docx") == "docx"
    assert detect(_write(tmp_path, "a.pdf", b"%PDF-1.4\n%..."), "a.pdf") == "pdf"
    assert detect(_write(tmp_path, "a.txt", "é".encode("utf-8")), "a.txt") == "txt"
    assert detect(_write(tmp_path, "a.csv", b"a;b\n1;2\n"), "a.csv") == "csv"


def test_refuses_misleading_extension(tmp_path):
    with pytest.raises(UnknownFormat) as err:
        detect(_write(tmp_path, "faux.pdf", make_docx()), "faux.pdf")
    assert "ne correspond pas" in str(err.value)


def test_refuses_unknown_and_empty(tmp_path):
    with pytest.raises(UnknownFormat):
        detect(_write(tmp_path, "prog.exe", b"MZ\x90\x00\x03\x00\x00\x00" * 10), "prog.exe")
    with pytest.raises(UnknownFormat):
        detect(_write(tmp_path, "vide.pdf", b""), "vide.pdf")


def test_refuses_archive_with_too_many_parts(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w/>")
        for i in range(21000):
            z.writestr(f"word/p{i}.xml", "")
    with pytest.raises(UnknownFormat) as err:
        detect(_write(tmp_path, "bombe.docx", buf.getvalue()), "bombe.docx")
    assert "trop d'éléments" in str(err.value)


def test_every_source_has_targets_and_no_self_conversion():
    for key, fmt in FORMATS.items():
        if not fmt.exts:
            continue
        targets = targets_for(key)
        assert targets, key
        assert key not in targets
