"""PDF to pictures, text, Excel, PowerPoint, or to a searchable PDF."""
from __future__ import annotations

import io
import os
import zipfile
from typing import Callable, List, Optional

from PIL import Image

from .base import ConversionError, fresh_dir
from .pdfdocx import _is_scanned, _scan_dpi, pdf_to_raw_pages

Progress = Optional[Callable[[float, str], None]]


def _open(path: str, max_pages: int):
    import pypdfium2 as pdfium

    try:
        doc = pdfium.PdfDocument(path)
    except Exception as exc:
        raise ConversionError("Ce PDF est protégé par un mot de passe ou endommagé : impossible de le lire.") from exc
    n = len(doc)
    if n == 0:
        raise ConversionError("Ce PDF ne contient aucune page.")
    if n > max_pages:
        raise ConversionError(f"Ce PDF compte {n} pages ; la limite est de {max_pages} pages par fichier.")
    return doc, n


def pdf_to_images(src: str, target: str, work: str, max_pages: int, progress: Progress = None, dpi: int = 150) -> str:
    """One picture per page. A single page comes back as a picture, several as a .zip."""
    doc, n = _open(src, max_pages)
    out_dir = fresh_dir(work, "pages-")
    files: List[str] = []
    try:
        for i in range(n):
            if progress:
                progress(i / n, f"Page {i + 1} sur {n}")
            page = doc[i]
            w_in, h_in = page.get_width() / 72.0, page.get_height() / 72.0
            scale = min(dpi, (30_000_000 / max(1e-6, w_in * h_in)) ** 0.5) / 72.0
            im = page.render(scale=scale).to_pil().convert("RGB")
            name = f"page-{i + 1:03d}.{target}"
            path = os.path.join(out_dir, name)
            if target == "jpg":
                im.save(path, "JPEG", quality=90, optimize=True)
            else:
                im.save(path, "PNG", optimize=True)
            files.append(path)
    finally:
        doc.close()
    if len(files) == 1:
        return files[0]
    archive = os.path.join(out_dir, "pages.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:
        for f in files:
            z.write(f, os.path.basename(f))
            os.remove(f)
    return archive


def pdf_to_text(src: str, work: str, langs: str, max_pages: int, progress: Progress = None) -> str:
    import pdfplumber
    import pypdfium2 as pdfium
    import pytesseract

    out = os.path.join(fresh_dir(work, "txt-"), "document.txt")
    try:
        plumb = pdfplumber.open(src)
    except Exception as exc:
        raise ConversionError("Ce PDF est protégé par un mot de passe ou endommagé : impossible de le lire.") from exc
    doc = pdfium.PdfDocument(src)
    parts: List[str] = []
    try:
        n = len(plumb.pages)
        if n > max_pages:
            raise ConversionError(f"Ce PDF compte {n} pages ; la limite est de {max_pages} pages par fichier.")
        for i, page in enumerate(plumb.pages):
            if progress:
                progress(i / n, f"Page {i + 1} sur {n}")
            text = ""
            if not _is_scanned(page):
                text = page.extract_text(layout=False) or ""
            if len(text.strip()) < 8:
                dpi = _scan_dpi(float(page.width), float(page.height))
                im = doc[i].render(scale=dpi / 72.0).to_pil().convert("L")
                try:
                    text = pytesseract.image_to_string(im, lang=langs, config="--oem 1 --psm 3")
                except pytesseract.TesseractError:
                    text = pytesseract.image_to_string(im, lang="eng", config="--oem 1 --psm 3")
            parts.append(text.strip())
            page.flush_cache()
    finally:
        plumb.close()
        doc.close()
    if not any(parts):
        raise ConversionError("Aucun texte n'a été trouvé dans ce document.")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n\n\f".join(parts).strip() + "\n")
    return out


def pdf_to_searchable(src: str, work: str, langs: str, max_pages: int, progress: Progress = None) -> str:
    """Scanned pages get an invisible text layer (select, search, copy). The page images are
    not touched: the recognised text is laid over the original page, so nothing is re-compressed."""
    import pdfplumber
    import pypdfium2 as pdfium
    import pytesseract
    from pypdf import PdfReader, PdfWriter, Transformation

    try:
        plumb = pdfplumber.open(src)
        reader = PdfReader(src)
    except Exception as exc:
        raise ConversionError("Ce PDF est protégé par un mot de passe ou endommagé : impossible de le lire.") from exc
    if reader.is_encrypted:
        plumb.close()
        raise ConversionError("Ce PDF est protégé par un mot de passe : impossible de le lire.")
    doc = pdfium.PdfDocument(src)
    writer = PdfWriter()
    try:
        n = len(plumb.pages)
        if n > max_pages:
            raise ConversionError(f"Ce PDF compte {n} pages ; la limite est de {max_pages} pages par fichier.")
        for i, page in enumerate(plumb.pages):
            if progress:
                progress(i / n, f"Reconnaissance du texte, page {i + 1} sur {n}")
            target = reader.pages[i]
            if _is_scanned(page) or len(page.chars) < 12:
                dpi = _scan_dpi(float(page.width), float(page.height))
                im = doc[i].render(scale=dpi / 72.0).to_pil().convert("L")
                config = f"--oem 1 --psm 3 --dpi {dpi} -c textonly_pdf=1"
                try:
                    data = pytesseract.image_to_pdf_or_hocr(im, extension="pdf", lang=langs, config=config)
                except pytesseract.TesseractError:
                    data = pytesseract.image_to_pdf_or_hocr(im, extension="pdf", lang="eng", config=config)
                layer = PdfReader(io.BytesIO(data)).pages[0]
                lw, lh = float(layer.mediabox.width), float(layer.mediabox.height)
                box = target.mediabox
                if lw > 0 and lh > 0:
                    op = Transformation().scale(float(box.width) / lw, float(box.height) / lh).translate(float(box.left), float(box.bottom))
                    if (target.get("/Rotate") or 0) % 360 == 0:
                        target.merge_transformed_page(layer, op)
            writer.add_page(target)
            page.flush_cache()
    finally:
        plumb.close()
        doc.close()
    out = os.path.join(fresh_dir(work, "ocr-"), "document.pdf")
    with open(out, "wb") as fh:
        writer.write(fh)
    return out


def pdf_to_pptx(src: str, work: str, max_pages: int, progress: Progress = None) -> str:
    """One slide per page, the page shown as a full-slide picture."""
    from pptx import Presentation
    from pptx.util import Emu

    doc, n = _open(src, max_pages)
    prs = Presentation()
    try:
        first = doc[0]
        w_pt, h_pt = first.get_width(), first.get_height()
        prs.slide_width = Emu(int(w_pt * 12700))
        prs.slide_height = Emu(int(h_pt * 12700))
        blank = prs.slide_layouts[6]
        for i in range(n):
            if progress:
                progress(i / n, f"Page {i + 1} sur {n}")
            page = doc[i]
            scale = min(150.0, (20_000_000 / max(1e-6, (page.get_width() / 72.0) * (page.get_height() / 72.0))) ** 0.5) / 72.0
            im = page.render(scale=scale).to_pil().convert("RGB")
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88, optimize=True)
            buf.seek(0)
            slide = prs.slides.add_slide(blank)
            pw, ph = page.get_width(), page.get_height()
            k = min(w_pt / pw, h_pt / ph)
            width, height = int(pw * k * 12700), int(ph * k * 12700)
            slide.shapes.add_picture(buf, (prs.slide_width - width) // 2, (prs.slide_height - height) // 2, width, height)
    finally:
        doc.close()
    out = os.path.join(fresh_dir(work, "pptx-"), "document.pptx")
    prs.save(out)
    return out


def pdf_to_xlsx(src: str, work: str, langs: str, max_pages: int, progress: Progress = None) -> str:
    """Tables go to cells; text outside tables is kept line by line in column A. One sheet per page."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    from .pdfdocx.layout import build_document
    from .pdfdocx.model import Para, PictureBlock, TableBlock

    raws = pdf_to_raw_pages(src, langs, max_pages, progress)
    pages = build_document(raws)
    wb = Workbook()
    wb.remove(wb.active)
    found = False
    for index, page in enumerate(pages, start=1):
        ws = wb.create_sheet(f"Page {index}")
        row = 1
        for block in list(page.blocks) + list(page.footer):
            if isinstance(block, TableBlock):
                if block.border <= 0:  # layout rows (picture beside text): keep the text only
                    for cell in block.cells:
                        for b in cell.blocks:
                            if isinstance(b, Para) and b.text.strip():
                                ws.cell(row=row, column=1, value=b.text.strip())
                                row += 1
                    continue
                found = True
                for cell in block.cells:
                    text = "\n".join(b.text.strip() for b in cell.blocks if isinstance(b, Para) and b.text.strip())
                    c = ws.cell(row=row + cell.r0, column=1 + cell.c0, value=_number(text))
                    bold = any(getattr(i, "bold", False) for b in cell.blocks if isinstance(b, Para) for i in b.inlines)
                    if bold:
                        c.font = Font(bold=True)
                    c.alignment = Alignment(wrap_text=True, vertical="top")
                    if cell.r1 > cell.r0 or cell.c1 > cell.c0:
                        ws.merge_cells(start_row=row + cell.r0, start_column=1 + cell.c0, end_row=row + cell.r1, end_column=1 + cell.c1)
                for ci in range(len(block.xs) - 1):
                    letter = ws.cell(row=1, column=1 + ci).column_letter
                    width = max(8.0, (block.xs[ci + 1] - block.xs[ci]) / 5.5)
                    ws.column_dimensions[letter].width = max(ws.column_dimensions[letter].width or 0, min(width, 80))
                row += len(block.ys) - 1 + 1
            elif isinstance(block, Para):
                text = block.text.strip()
                if text:
                    found = True
                    ws.cell(row=row, column=1, value=text)
                    row += 1
            elif isinstance(block, PictureBlock):
                continue
    if not found:
        raise ConversionError("Aucun tableau ni texte exploitable n'a été trouvé dans ce PDF.")
    out = os.path.join(fresh_dir(work, "xlsx-"), "document.xlsx")
    wb.save(out)
    return out


def _number(text: str):
    """Numbers written the French way ("1 234,50", "12 %") become real numbers."""
    t = text.replace(" ", " ").strip()
    if not t or len(t) > 18 or "\n" in t:
        return text
    core = t.replace(" ", "")
    if core.startswith("0") and len(core) > 1 and core[1].isdigit():
        return text  # phone numbers, postcodes, identifiers
    try:
        if core.isdigit() or (core.startswith("-") and core[1:].isdigit()):
            return int(core)
        if core.count(",") == 1 and core.replace(",", "").replace("-", "").isdigit():
            return float(core.replace(",", "."))
        if core.count(".") == 1 and core.replace(".", "").replace("-", "").isdigit():
            return float(core)
    except ValueError:
        pass
    return text
