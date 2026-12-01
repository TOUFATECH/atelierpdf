"""PDF or picture of a document -> editable Word file.

Pages with a real text layer are read exactly (text, fonts, tables, pictures); scanned pages
and photos go through the cleaning + OCR path of `scan.py`. Both end in the same layout step.
"""
from __future__ import annotations

import os
from typing import Callable, List, Optional

import numpy as np
from PIL import Image, ImageOps

from .layout import build_document
from .model import RawPage
from .writer import write_docx

Image.MAX_IMAGE_PIXELS = 120_000_000  # refuse decompression bombs


class ConversionError(Exception):
    """A problem worth showing to the user (message in French)."""


SCAN_DPI = 300
MAX_PIXELS = 36_000_000


def _scan_dpi(width_pt: float, height_pt: float) -> int:
    inches = max(1e-3, (width_pt / 72.0) * (height_pt / 72.0))
    return int(max(110, min(SCAN_DPI, (MAX_PIXELS / inches) ** 0.5)))


def _is_scanned(page) -> bool:
    area = float(page.width) * float(page.height)
    chars = len(page.chars)
    biggest = 0.0
    for im in page.images:
        w = max(0.0, min(float(im["x1"]), float(page.width)) - max(float(im["x0"]), 0.0))
        h = max(0.0, min(float(im["bottom"]), float(page.height)) - max(float(im["top"]), 0.0))
        biggest = max(biggest, w * h)
    if biggest >= 0.85 * area:
        return True            # a full-page picture: a scan (its hidden OCR text, if any, is redone)
    if chars < 12 and biggest >= 0.2 * area:
        return True
    return False


def pdf_to_raw_pages(path: str, langs: str, max_pages: int, progress: Optional[Callable[[float, str], None]]) -> List[RawPage]:
    import pdfplumber
    import pypdfium2 as pdfium

    from .digital import extract_page
    from .scan import extract_scan

    raws: List[RawPage] = []
    try:
        plumb = pdfplumber.open(path)
    except Exception as exc:  # encrypted or damaged file
        raise ConversionError("Ce PDF est protégé par un mot de passe ou endommagé : impossible de le lire.") from exc
    try:
        doc = pdfium.PdfDocument(path)
    except Exception as exc:
        plumb.close()
        raise ConversionError("Ce PDF est protégé par un mot de passe ou endommagé : impossible de le lire.") from exc
    try:
        total = len(plumb.pages)
        if total == 0:
            raise ConversionError("Ce PDF ne contient aucune page.")
        if total > max_pages:
            raise ConversionError(f"Ce PDF compte {total} pages ; la limite est de {max_pages} pages par fichier.")
        for index, page in enumerate(plumb.pages):
            if progress:
                progress(index / total, f"Lecture de la page {index + 1} sur {total}")
            cache = {}

            def raster(dpi: int, _i=index, _c=cache) -> Image.Image:
                if dpi not in _c:
                    _c.clear()
                    _c[dpi] = doc[_i].render(scale=dpi / 72.0).to_pil().convert("RGB")
                return _c[dpi]

            if _is_scanned(page):
                dpi = _scan_dpi(float(page.width), float(page.height))
                raw = extract_scan(np.asarray(raster(dpi)), dpi, langs)
                raw.width, raw.height = float(page.width), float(page.height)
            else:
                raw = extract_page(page, raster)
                if not raw.words and not raw.tables and not raw.pictures:
                    # nothing readable as text (outlined fonts, vector drawing): fall back to OCR
                    dpi = _scan_dpi(float(page.width), float(page.height))
                    raw = extract_scan(np.asarray(raster(dpi)), dpi, langs)
                    raw.width, raw.height = float(page.width), float(page.height)
            raws.append(raw)
            page.flush_cache()
    finally:
        plumb.close()
        doc.close()
    return raws


def image_to_raw_pages(path: str, langs: str, max_pages: int, progress: Optional[Callable[[float, str], None]]) -> List[RawPage]:
    from .scan import extract_scan

    try:
        im = Image.open(path)
    except Exception as exc:
        raise ConversionError("Cette image est illisible ou son format n'est pas pris en charge.") from exc
    frames = min(getattr(im, "n_frames", 1), max_pages)
    raws: List[RawPage] = []
    for f in range(frames):
        if progress:
            progress(f / frames, f"Lecture de l'image {f + 1} sur {frames}")
        im.seek(f)
        frame = ImageOps.exif_transpose(im).convert("RGB")
        dpi = None
        info = im.info.get("dpi")
        if info and 70 <= float(info[0]) <= 1200:
            dpi = float(info[0])
        w, h = frame.size
        if dpi is None or dpi in (72.0, 96.0):
            # phone photos carry no real resolution: assume the sheet is A4 (or the nearest)
            long_side_in = 11.69 if 1.25 <= max(w, h) / max(1, min(w, h)) <= 1.6 else 11.0
            dpi = max(w, h) / long_side_in
        if w * h > MAX_PIXELS:
            k = (MAX_PIXELS / (w * h)) ** 0.5
            frame = frame.resize((int(w * k), int(h * k)), Image.LANCZOS)
            dpi *= k
        if dpi < 150:  # small picture: enlarge so the OCR has enough pixels per letter
            k = min(3.0, 200.0 / dpi)
            frame = frame.resize((int(frame.width * k), int(frame.height * k)), Image.LANCZOS)
            dpi *= k
        raws.append(extract_scan(np.asarray(frame), dpi, langs))
    return raws


def convert_to_docx(
    src: str,
    out: str,
    *,
    kind: str = "pdf",
    langs: str = "fra+eng",
    max_pages: int = 200,
    title: str = "",
    progress: Optional[Callable[[float, str], None]] = None,
) -> dict:
    """Convert a PDF (`kind="pdf"`) or an image (`kind="image"`) into a .docx file."""
    if kind == "pdf":
        raws = pdf_to_raw_pages(src, langs, max_pages, progress)
    else:
        raws = image_to_raw_pages(src, langs, max_pages, progress)
    if not any(r.words or r.tables or r.pictures for r in raws):
        raise ConversionError("Aucun texte ni image exploitable n'a été trouvé dans ce document.")
    if progress:
        progress(0.92, "Mise en page du document Word")
    pages = build_document(raws)
    write_docx(pages, out, title=title or os.path.splitext(os.path.basename(src))[0], lang="fr-FR")
    return {
        "pages": len(raws),
        "scanned_pages": sum(1 for r in raws if r.scanned),
        "words": sum(len(r.words) for r in raws),
    }
