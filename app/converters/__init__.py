"""Conversion dispatcher: one entry point for every source -> target pair."""
from __future__ import annotations

import os
from typing import Callable, Optional

from ..formats import FORMATS, targets_for
from .base import ConversionError, fresh_dir

Progress = Optional[Callable[[float, str], None]]

__all__ = ["convert", "ConversionError"]


def convert(
    src: str,
    src_fmt: str,
    target: str,
    work: str,
    *,
    langs: str = "fra+eng",
    max_pages: int = 200,
    title: str = "",
    progress: Progress = None,
) -> str:
    """Convert `src` (format `src_fmt`) to `target`; returns the path of the file written in `work`."""
    if target not in targets_for(src_fmt):
        raise ConversionError("Cette conversion n'est pas proposée pour ce type de fichier.")
    family = FORMATS[src_fmt].family

    if family == "pdf":
        from . import pdfs
        from .pdfdocx import convert_to_docx

        if target in ("docx", "odt", "rtf"):
            out = os.path.join(fresh_dir(work, "docx-"), "document.docx")
            convert_to_docx(src, out, kind="pdf", langs=langs, max_pages=max_pages, title=title, progress=progress)
            if target == "docx":
                return out
            from .office import libreoffice

            if progress:
                progress(0.96, "Enregistrement au format demandé")
            return libreoffice(out, target, work)
        if target == "txt":
            return pdfs.pdf_to_text(src, work, langs, max_pages, progress)
        if target == "xlsx":
            return pdfs.pdf_to_xlsx(src, work, langs, max_pages, progress)
        if target == "pptx":
            return pdfs.pdf_to_pptx(src, work, max_pages, progress)
        if target in ("jpg", "png"):
            return pdfs.pdf_to_images(src, target, work, max_pages, progress)
        if target == "pdfocr":
            return pdfs.pdf_to_searchable(src, work, langs, max_pages, progress)

    if family == "image":
        from . import images

        if target == "pdf":
            return images.image_to_pdf(src, work)
        if target == "docx":
            from .pdfdocx import convert_to_docx

            out = os.path.join(fresh_dir(work, "docx-"), "document.docx")
            convert_to_docx(src, out, kind="image", langs=langs, max_pages=max_pages, title=title, progress=progress)
            return out
        if target == "txt":
            return _image_to_text(src, work, langs)
        return images.convert_image(src, target, work)

    from .office import convert_office

    if progress:
        progress(0.3, "Conversion en cours")
    return convert_office(src, src_fmt, target, work, title=title)


def _image_to_text(src: str, work: str, langs: str) -> str:
    import pytesseract
    from PIL import Image, ImageOps

    try:
        im = Image.open(src)
    except Exception as exc:
        raise ConversionError("Cette image est illisible ou son format n'est pas pris en charge.") from exc
    parts = []
    for i in range(min(getattr(im, "n_frames", 1), 50)):
        im.seek(i)
        frame = ImageOps.exif_transpose(im).convert("L")
        if max(frame.size) < 1500:  # small pictures are read better once enlarged
            k = min(3.0, 2000.0 / max(frame.size))
            frame = frame.resize((int(frame.width * k), int(frame.height * k)), Image.LANCZOS)
        try:
            parts.append(pytesseract.image_to_string(frame, lang=langs, config="--oem 1 --psm 3").strip())
        except pytesseract.TesseractError:
            parts.append(pytesseract.image_to_string(frame, lang="eng", config="--oem 1 --psm 3").strip())
    if not any(parts):
        raise ConversionError("Aucun texte n'a été trouvé dans cette image.")
    out = os.path.join(fresh_dir(work, "txt-"), "document.txt")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n\n".join(p for p in parts if p) + "\n")
    return out
