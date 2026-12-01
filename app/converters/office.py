"""Office documents: LibreOffice for layout-faithful conversions, pandoc for structural ones."""
from __future__ import annotations

import csv
import io
import os
import shutil
from typing import Optional

from .base import ConversionError, fresh_dir, have, run, single_output

# LibreOffice export filters (the extension alone is ambiguous for a few targets)
LO_TARGET = {
    "pdf": "pdf",
    "docx": "docx:MS Word 2007 XML",
    "doc": "doc:MS Word 97",
    "odt": "odt:writer8",
    "rtf": "rtf:Rich Text Format",
    "txt": "txt:Text (encoded):UTF8",
    "html": "html",
    "xlsx": "xlsx:Calc MS Excel 2007 XML",
    "xls": "xls:MS Excel 97",
    "ods": "ods:calc8",
    # field separator ";" (what Excel expects in French), text delimiter ", UTF-8
    "csv": "csv:Text - txt - csv (StarCalc):59,34,76,1",
    "pptx": "pptx:Impress MS PowerPoint 2007 XML",
    "odp": "odp:impress8",
}
LO_EXT = {k: "." + v.split(":")[0] for k, v in LO_TARGET.items()}


# Settings written into every throw-away profile: documents never run macros and never
# refresh links to other files or to the network (linked sections, pictures, DDE, WEBSERVICE).
_LO_SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>1</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="FirstRun" oor:op="fuse"><value>false</value></prop></item>
</oor:items>
"""


def libreoffice(src: str, target: str, work: str, timeout: int = 240, infilter: Optional[str] = None) -> str:
    """Convert with a throw-away, locked-down LibreOffice profile (several conversions can run
    side by side; macros are never run and links to other files or addresses are never followed)."""
    if not have("soffice"):
        raise ConversionError("LibreOffice n'est pas installé sur ce serveur : cette conversion est indisponible.")
    profile = fresh_dir(work, "lo-profile-")
    os.makedirs(os.path.join(profile, "user"), exist_ok=True)
    with open(os.path.join(profile, "user", "registrymodifications.xcu"), "w", encoding="utf-8") as fh:
        fh.write(_LO_SETTINGS)
    out_dir = fresh_dir(work, "lo-out-")
    cmd = [
        "soffice",
        f"-env:UserInstallation=file://{profile}",
        "--headless",
        "--invisible",
        "--norestore",
        "--nolockcheck",
        "--nodefault",
        "--nofirststartwizard",
    ]
    if infilter:
        cmd.append(f"--infilter={infilter}")
    cmd += ["--convert-to", LO_TARGET[target], "--outdir", out_dir, src]
    try:
        run(cmd, timeout=timeout, cwd=work, env={"HOME": profile})
        return single_output(out_dir, LO_EXT[target])
    finally:
        shutil.rmtree(profile, ignore_errors=True)


PANDOC_FROM = {"md": "markdown", "html": "html", "epub": "epub", "docx": "docx", "odt": "odt", "rtf": "rtf"}
PANDOC_TO = {"md": "gfm", "html": "html5", "epub": "epub3", "docx": "docx", "odt": "odt", "rtf": "rtf", "txt": "plain"}
PANDOC_EXT = {"md": ".md", "html": ".html", "epub": ".epub", "docx": ".docx", "odt": ".odt", "rtf": ".rtf", "txt": ".txt"}
# writers that need pandoc's own template files (unreadable from inside its sandbox)
NEEDS_DATA = {"docx", "odt", "epub"}


def _pandoc_run(args, work: str, timeout: int, out: str) -> None:
    res = run(["pandoc", "+RTS", "-M768m", "-RTS", *args], timeout=timeout, cwd=work)
    if res.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        raise ConversionError("Ce document n'a pas pu être lu : il est peut-être endommagé.")


_IMG_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"), (b"GIF87a", "image/gif"), (b"GIF89a", "image/gif"))
_INLINE_OK = ("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/gif;base64,")
_MAX_PICTURE = 15 * 1024 * 1024
_MAX_PICTURES_TOTAL = 80 * 1024 * 1024


class _Pictures:
    """Pictures stored inside the visitor's own document (a .docx, .odt or .epub is a zip).

    A document can name anything as a "picture": a file of the server (`![](/etc/passwd)`) or an
    internal address (`<img src="http://10.0.0.1/…">`), which pandoc would fetch and pack into
    the result. So pictures are only ever taken from the uploaded file itself."""

    def __init__(self, container: Optional[str]):
        self.zip = None
        self.total = 0
        if container:
            import zipfile

            try:
                self.zip = zipfile.ZipFile(container)
                self.names = {n: n for n in self.zip.namelist()}
            except (zipfile.BadZipFile, OSError):
                self.zip = None

    def data_uri(self, target: str) -> Optional[str]:
        import base64
        import posixpath
        from urllib.parse import unquote

        if target.startswith(_INLINE_OK):
            return target if len(target) < _MAX_PICTURE * 2 else None
        if self.zip is None or "://" in target or target.startswith(("/", "\\", "data:")):
            return None
        want = posixpath.normpath(unquote(target)).lstrip("./")
        if not want or want.startswith(".."):
            return None
        hit = next((n for n in self.names if n == want or n.endswith("/" + want)), None)
        if hit is None:
            return None
        info = self.zip.getinfo(hit)
        if info.file_size > _MAX_PICTURE or self.total + info.file_size > _MAX_PICTURES_TOTAL:
            return None
        with self.zip.open(hit) as fh:
            data = fh.read(_MAX_PICTURE + 1)
        mime = next((m for magic, m in _IMG_MAGIC if data.startswith(magic)), None)
        if mime is None or len(data) > _MAX_PICTURE:
            return None
        self.total += len(data)
        return f"data:{mime};base64," + base64.b64encode(data).decode("ascii")

    def close(self) -> None:
        if self.zip is not None:
            self.zip.close()


def _sanitise_ast(node, pictures: "_Pictures"):
    """Drop everything a writer would have to fetch: raw fragments go, pictures stay only when
    their data comes from the uploaded document itself (they become inline data)."""
    if isinstance(node, list):
        out = []
        for item in node:
            if isinstance(item, dict) and item.get("t") in ("RawBlock", "RawInline"):
                continue
            if isinstance(item, dict) and item.get("t") == "Image":
                attr, alt, target = item["c"]
                uri = pictures.data_uri(str(target[0])) if isinstance(target, list) and target else None
                if uri:
                    out.append({"t": "Image", "c": [_sanitise_ast(attr, pictures), _sanitise_ast(alt, pictures), [uri, ""]]})
                else:
                    out.extend(_sanitise_ast(alt, pictures))
                continue
            out.append(_sanitise_ast(item, pictures))
        return out
    if isinstance(node, dict):
        return {k: _sanitise_ast(v, pictures) for k, v in node.items()}
    return node


def pandoc(src: str, src_fmt: str, target: str, work: str, timeout: int = 120, title: str = "") -> str:
    """Convert with pandoc in three steps so that nothing outside the uploaded file is ever read:
    1. the document is parsed inside pandoc's sandbox into a tree;
    2. the tree is cleaned here (raw fragments dropped, pictures taken from the document only);
    3. the cleaned tree is written in the requested format."""
    import json

    if not have("pandoc"):
        raise ConversionError("pandoc n'est pas installé sur ce serveur : cette conversion est indisponible.")
    out_dir = fresh_dir(work, "pandoc-out-")
    out = os.path.join(out_dir, "document" + PANDOC_EXT[target])
    tree = os.path.join(out_dir, "arbre.json")

    _pandoc_run(["--sandbox", "-f", PANDOC_FROM[src_fmt], "-t", "json", "-o", tree, src], work, timeout, tree)
    with open(tree, encoding="utf-8") as fh:
        ast = json.load(fh)
    pictures = _Pictures(src if src_fmt in ("docx", "odt", "epub") else None)
    try:
        ast["blocks"] = _sanitise_ast(ast.get("blocks", []), pictures)
    finally:
        pictures.close()
    ast["meta"] = {"title": {"t": "MetaString", "c": title or "Document"}} if target in ("html", "epub") else {}
    with open(tree, "w", encoding="utf-8") as fh:
        json.dump(ast, fh)

    args = ["-f", "json", "-t", PANDOC_TO[target], "--wrap=none", "-o", out]
    if target not in NEEDS_DATA:
        args.insert(0, "--sandbox")
    if target in ("html", "rtf"):
        args.append("--standalone")
    _pandoc_run(args + [tree], work, timeout, out)
    os.remove(tree)
    if target == "md":
        _tidy_markdown(out)
    return out


def _tidy_markdown(path: str) -> None:
    """Remove the empty anchors and wrappers pandoc leaves when the source was HTML or EPUB."""
    import re

    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    text = re.sub(r"<span id=\"[^\"]*\"></span>\s*", "", text)
    text = re.sub(r"</?(?:div|section|span)[^>]*>\n?", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def text_to_html(src: str, work: str) -> str:
    """Plain text as a minimal HTML page (paragraphs on blank lines, line breaks kept)."""
    import html

    text = decode_text(src).replace("\r\n", "\n").replace("\r", "\n")
    paras = [p for p in text.split("\n\n") if p.strip()]
    body = "\n".join("<p>" + html.escape(p.strip("\n")).replace("\n", "<br>\n") + "</p>" for p in paras)
    out = os.path.join(fresh_dir(work, "txt-"), "document.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("<!doctype html><html><head><meta charset=\"utf-8\"><title></title></head><body>\n" + body + "\n</body></html>\n")
    return out


def decode_text(path: str) -> str:
    """Read a text file whatever its encoding: UTF-8, UTF-16 with a byte-order mark, or the
    Windows encoding used by older French files (guessing libraries get short texts wrong)."""
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def normalise_text_file(src: str, work: str, ext: str) -> str:
    """Copy of a text file re-encoded as UTF-8 (LibreOffice and pandoc then read it reliably)."""
    out = os.path.join(fresh_dir(work, "txt-"), "document" + ext)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(decode_text(src).replace("\r\n", "\n").replace("\r", "\n"))
    return out


def csv_to_xlsx(src: str, work: str) -> str:
    """CSV -> Excel with the delimiter and the encoding worked out from the file."""
    from openpyxl import Workbook

    text = decode_text(src)
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
        delim = dialect.delimiter
    except csv.Error:
        first = sample.splitlines()[0] if sample.splitlines() else ""
        delim = max(";,\t|", key=first.count) if first else ","
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("Feuille1")
    rows = 0
    for row in csv.reader(io.StringIO(text), delimiter=delim):
        out_row = []
        for cell in row:
            v = cell.strip()
            num = v.replace(" ", "").replace(" ", "")
            # keep identifiers (leading zeros, long digit strings) as text
            if num and not (num.startswith("0") and len(num) > 1 and num[1].isdigit()) and len(num) <= 15:
                try:
                    out_row.append(int(num))
                    continue
                except ValueError:
                    pass
                try:
                    if num.count(",") == 1 and "." not in num:
                        out_row.append(float(num.replace(",", ".")))
                        continue
                    if num.count(".") == 1 and "," not in num:
                        out_row.append(float(num))
                        continue
                except ValueError:
                    pass
            out_row.append(cell)
        ws.append(out_row)
        rows += 1
        if rows > 1_000_000:
            raise ConversionError("Ce fichier CSV dépasse la limite d'un million de lignes d'un classeur Excel.")
    out = os.path.join(fresh_dir(work, "csv-"), "document.xlsx")
    wb.save(out)
    return out


def convert_office(src: str, src_fmt: str, target: str, work: str, title: str = "") -> str:
    """Text documents, spreadsheets and presentations to any of their targets."""
    # ---- inputs that need preparing
    if src_fmt in ("txt", "md", "html", "csv"):
        src = normalise_text_file(src, work, {"txt": ".txt", "md": ".md", "html": ".html", "csv": ".csv"}[src_fmt])
    if src_fmt == "csv":
        if target == "xlsx":
            return csv_to_xlsx(src, work)
        src, src_fmt = csv_to_xlsx(src, work), "xlsx"
    if src_fmt == "txt" and target == "md":
        return src  # plain text is already valid Markdown
    if src_fmt == "txt" and target == "epub":
        src, src_fmt = text_to_html(src, work), "html"

    txt_filter = "Text (encoded):UTF8,LF,,," if src_fmt == "txt" else None
    structural = {"md", "html", "epub"}
    if src_fmt in structural or target in ("md", "epub"):
        # pandoc understands the structure (headings, lists, links); LibreOffice does the page layout
        if src_fmt in structural and target in ("md", "html", "epub", "docx", "odt", "rtf", "txt"):
            return pandoc(src, src_fmt, target, work, title=title)
        if src_fmt in structural:  # -> pdf: through Word, then LibreOffice
            mid = pandoc(src, src_fmt, "docx", work, title=title)
            return libreoffice(mid, target, work)
        # office document -> md / epub
        if src_fmt not in ("docx", "odt"):
            src, src_fmt = libreoffice(src, "docx", work, infilter=txt_filter), "docx"
        return pandoc(src, src_fmt, target, work, title=title)

    if target == "html" and src_fmt in ("docx", "odt"):
        return pandoc(src, src_fmt, "html", work, title=title)  # clean, self-contained page
    return libreoffice(src, target, work, infilter=txt_filter)
