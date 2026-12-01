"""Developer helper: run every offered conversion on a folder of sample files.

Usage: python3 tests/dev_matrix.py <samples-dir> <outdir> [only-source-key]
Prints one line per conversion: OK / ERREUR, time, size and a sanity check of the output.
"""
import os
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.converters import ConversionError, convert  # noqa: E402
from app.formats import FORMATS, detect, targets_for  # noqa: E402

samples, outdir = Path(sys.argv[1]), Path(sys.argv[2])
only = sys.argv[3] if len(sys.argv) > 3 else None
outdir.mkdir(parents=True, exist_ok=True)


def check(path: str, target: str) -> str:
    head = open(path, "rb").read(8)
    size = os.path.getsize(path)
    if size == 0:
        return "VIDE"
    ext = os.path.splitext(path)[1].lower()
    if ext == ".zip":
        return f"zip {len(zipfile.ZipFile(path).namelist())} fichiers"
    if target in ("pdf", "pdfocr"):
        return "pdf ok" if head.startswith(b"%PDF") else "PAS UN PDF"
    if target in ("docx", "xlsx", "pptx", "odt", "ods", "odp", "epub"):
        try:
            return f"zip ok ({len(zipfile.ZipFile(path).namelist())} parties)"
        except zipfile.BadZipFile:
            return "ARCHIVE INVALIDE"
    if target in ("jpg", "png", "webp", "tiff", "gif", "bmp"):
        from PIL import Image

        im = Image.open(path)
        return f"image {im.size[0]}x{im.size[1]} {im.mode}"
    if target in ("txt", "md", "html", "csv", "rtf"):
        text = open(path, "rb").read(400).decode("utf-8", "replace").replace("\n", " ")
        return "texte: " + text[:70]
    return "?"


failures = 0
total = 0
for f in sorted(samples.iterdir()):
    if not f.is_file():
        continue
    try:
        src_fmt = detect(str(f), f.name)
    except Exception as exc:
        print(f"{f.name:18s} DETECTION: {exc}")
        failures += 1
        continue
    if only and src_fmt != only:
        continue
    for target in targets_for(src_fmt):
        total += 1
        work = tempfile.mkdtemp(prefix="matrix-")
        t = time.time()
        try:
            out = convert(str(f), src_fmt, target, work, title=f.stem)
            ext = os.path.splitext(out)[1]
            dest = outdir / f"{f.stem}__{src_fmt}_vers_{target}{ext}"
            shutil.copy(out, dest)
            print(f"{f.name:18s} {src_fmt:5s} -> {target:6s} OK     {time.time()-t:5.1f}s {os.path.getsize(dest)/1024:8.1f} Ko  {check(str(dest), target)}")
        except ConversionError as exc:
            failures += 1
            print(f"{f.name:18s} {src_fmt:5s} -> {target:6s} ERREUR {time.time()-t:5.1f}s  {exc}")
        except Exception as exc:  # a bug
            failures += 1
            print(f"{f.name:18s} {src_fmt:5s} -> {target:6s} BUG    {time.time()-t:5.1f}s  {type(exc).__name__}: {exc}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
print(f"\n{total} conversions, {failures} échec(s)")
