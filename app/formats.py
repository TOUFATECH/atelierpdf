"""File formats: names shown to visitors, detection from the file's content, and which
conversions are offered for each kind of document."""
from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Format:
    key: str
    label: str            # short name shown in the interface
    long: str             # descriptive name
    ext: str              # extension of files we write
    exts: tuple           # extensions accepted on upload
    mime: str
    family: str           # pdf | text | sheet | slides | image


FORMATS: Dict[str, Format] = {
    f.key: f
    for f in [
        Format("pdf", "PDF", "document PDF", ".pdf", (".pdf",), "application/pdf", "pdf"),
        Format("docx", "Word", "document Word (.docx)", ".docx", (".docx",), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "text"),
        Format("doc", "Word 97-2003", "document Word 97-2003 (.doc)", ".doc", (".doc",), "application/msword", "text"),
        Format("odt", "OpenDocument", "texte OpenDocument (.odt)", ".odt", (".odt",), "application/vnd.oasis.opendocument.text", "text"),
        Format("rtf", "RTF", "texte enrichi (.rtf)", ".rtf", (".rtf",), "application/rtf", "text"),
        Format("txt", "Texte", "texte brut (.txt)", ".txt", (".txt", ".text"), "text/plain; charset=utf-8", "text"),
        Format("html", "HTML", "page web (.html)", ".html", (".html", ".htm"), "text/html; charset=utf-8", "text"),
        Format("md", "Markdown", "texte Markdown (.md)", ".md", (".md", ".markdown"), "text/markdown; charset=utf-8", "text"),
        Format("epub", "EPUB", "livre numérique (.epub)", ".epub", (".epub",), "application/epub+zip", "text"),
        Format("xlsx", "Excel", "classeur Excel (.xlsx)", ".xlsx", (".xlsx",), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "sheet"),
        Format("xls", "Excel 97-2003", "classeur Excel 97-2003 (.xls)", ".xls", (".xls",), "application/vnd.ms-excel", "sheet"),
        Format("ods", "OpenDocument Calc", "classeur OpenDocument (.ods)", ".ods", (".ods",), "application/vnd.oasis.opendocument.spreadsheet", "sheet"),
        Format("csv", "CSV", "tableau CSV (.csv)", ".csv", (".csv", ".tsv"), "text/csv; charset=utf-8", "sheet"),
        Format("pptx", "PowerPoint", "présentation PowerPoint (.pptx)", ".pptx", (".pptx",), "application/vnd.openxmlformats-officedocument.presentationml.presentation", "slides"),
        Format("ppt", "PowerPoint 97-2003", "présentation PowerPoint 97-2003 (.ppt)", ".ppt", (".ppt",), "application/vnd.ms-powerpoint", "slides"),
        Format("odp", "OpenDocument Impress", "présentation OpenDocument (.odp)", ".odp", (".odp",), "application/vnd.oasis.opendocument.presentation", "slides"),
        Format("jpg", "JPG", "image JPEG (.jpg)", ".jpg", (".jpg", ".jpeg", ".jfif"), "image/jpeg", "image"),
        Format("png", "PNG", "image PNG (.png)", ".png", (".png",), "image/png", "image"),
        Format("webp", "WebP", "image WebP (.webp)", ".webp", (".webp",), "image/webp", "image"),
        Format("gif", "GIF", "image GIF (.gif)", ".gif", (".gif",), "image/gif", "image"),
        Format("bmp", "BMP", "image BMP (.bmp)", ".bmp", (".bmp",), "image/bmp", "image"),
        Format("tiff", "TIFF", "image TIFF (.tiff)", ".tiff", (".tif", ".tiff"), "image/tiff", "image"),
        # an output-only pseudo format: a scanned PDF made searchable
        Format("pdfocr", "PDF sélectionnable", "PDF dont le texte devient sélectionnable (OCR)", ".pdf", (), "application/pdf", "pdf"),
    ]
}

# what each family of documents can be turned into, most useful first
TARGETS: Dict[str, List[str]] = {
    "pdf": ["docx", "xlsx", "pptx", "jpg", "png", "txt", "odt", "rtf", "pdfocr"],
    "text": ["pdf", "docx", "odt", "rtf", "txt", "html", "md", "epub"],
    "sheet": ["pdf", "xlsx", "ods", "csv", "html"],
    "slides": ["pdf", "pptx", "odp"],
    "image": ["pdf", "docx", "txt", "jpg", "png", "webp", "tiff"],
}

EXT_TO_KEY: Dict[str, str] = {e: f.key for f in FORMATS.values() for e in f.exts}
ZIP_OUTPUT = {"jpg", "png"}       # one file per page: several pages come back as a .zip


def targets_for(src: str) -> List[str]:
    fmt = FORMATS.get(src)
    if fmt is None:
        return []
    out = [t for t in TARGETS[fmt.family] if t != src]
    if src == "epub":
        out = [t for t in out if t != "rtf"]
    return out


def accepted_extensions() -> List[str]:
    return sorted(EXT_TO_KEY)


class UnknownFormat(Exception):
    pass


MAX_ZIP_ENTRIES = 20_000
MAX_ZIP_EXPANDED = 1_500_000_000


def _zip_guard(path: str) -> None:
    """Read the archive's own summary before opening it: a document is never made of
    hundreds of thousands of parts (such files are built to exhaust a server)."""
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        fh.seek(max(0, size - 66_000))
        tail = fh.read()
    i = tail.rfind(b"PK\x05\x06")
    if i < 0 or len(tail) - i < 22:
        raise UnknownFormat("Ce fichier est endommagé : il n'a pas pu être ouvert.")
    entries = int.from_bytes(tail[i + 10:i + 12], "little")
    directory = int.from_bytes(tail[i + 12:i + 16], "little")
    if entries >= 0xFFFF or entries > MAX_ZIP_ENTRIES or directory > 16_000_000:
        raise UnknownFormat("Ce document contient trop d'éléments pour être converti ici.")


def _zip_kind(path: str) -> Optional[str]:
    _zip_guard(path)
    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_ZIP_EXPANDED:
                raise UnknownFormat("Ce document est trop volumineux une fois décompressé.")
            names = set(z.namelist())
            if "mimetype" in names:
                mt = z.read("mimetype")[:80].decode("ascii", "ignore").strip()
                return {
                    "application/vnd.oasis.opendocument.text": "odt",
                    "application/vnd.oasis.opendocument.spreadsheet": "ods",
                    "application/vnd.oasis.opendocument.presentation": "odp",
                    "application/epub+zip": "epub",
                }.get(mt)
            if "[Content_Types].xml" in names:
                if any(n.startswith("word/") for n in names):
                    return "docx"
                if any(n.startswith("xl/") for n in names):
                    return "xlsx"
                if any(n.startswith("ppt/") for n in names):
                    return "pptx"
    except (zipfile.BadZipFile, OSError, KeyError):
        return None
    return None


def detect(path: str, filename: str) -> str:
    """Return the format key of an uploaded file, judged by its content.

    The extension only helps where the content cannot tell (old Office files, plain text).
    Raises UnknownFormat with a message for the visitor."""
    ext = os.path.splitext(filename)[1].lower()
    claimed = EXT_TO_KEY.get(ext)
    with open(path, "rb") as fh:
        head = fh.read(4096)
    if not head:
        raise UnknownFormat("Ce fichier est vide.")

    found: Optional[str] = None
    if head.startswith(b"%PDF-") or b"%PDF-" in head[:1024]:
        found = "pdf"
    elif head.startswith(b"PK\x03\x04"):
        found = _zip_kind(path)
        if found is None:
            raise UnknownFormat("Cette archive n'est pas un document Office, OpenDocument ou EPUB reconnu.")
    elif head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        found = claimed if claimed in ("doc", "xls", "ppt") else None
        if found is None:
            raise UnknownFormat("Ancien fichier Office non reconnu : renommez-le en .doc, .xls ou .ppt selon son contenu.")
    elif head.startswith(b"{\\rtf"):
        found = "rtf"
    elif head.startswith(b"\xff\xd8\xff"):
        found = "jpg"
    elif head.startswith(b"\x89PNG\r\n\x1a\n"):
        found = "png"
    elif head.startswith((b"GIF87a", b"GIF89a")):
        found = "gif"
    elif head.startswith(b"BM") and claimed == "bmp":
        found = "bmp"
    elif head.startswith((b"II*\x00", b"MM\x00*")):
        found = "tiff"
    elif head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        found = "webp"
    else:
        # text formats: no binary zeros, and an extension we know
        if b"\x00" in head:
            raise UnknownFormat("Ce type de fichier n'est pas pris en charge.")
        if claimed in ("txt", "csv", "html", "md"):
            found = claimed
        elif head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
            found = "html"
        elif claimed is None and ext == "":
            found = "txt"
        else:
            raise UnknownFormat("Ce type de fichier n'est pas pris en charge.")

    if claimed and claimed != found and not ({claimed, found} <= {"txt", "md", "csv", "html"}):
        raise UnknownFormat(
            f"Le contenu de ce fichier ({FORMATS[found].label}) ne correspond pas à son extension « {ext} »."
        )
    return found
