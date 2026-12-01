"""Developer helper: convert a file to .docx and render it to PNG for a visual check.

Usage: python3 tests/dev_convert.py <input.pdf|image> <outdir>
"""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.converters.pdfdocx import convert_to_docx  # noqa: E402

src, outdir = Path(sys.argv[1]), Path(sys.argv[2])
outdir.mkdir(parents=True, exist_ok=True)
out = outdir / (src.stem + ".docx")
t = time.time()
kind = "pdf" if src.suffix.lower() == ".pdf" else "image"
info = convert_to_docx(str(src), str(out), kind=kind, progress=lambda f, m: None)
print(f"{src.name}: {info} in {time.time()-t:.1f}s -> {out}")
subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(outdir), str(out)], capture_output=True, timeout=180)
pdf = out.with_suffix(".pdf")
if pdf.exists():
    subprocess.run(["pdftoppm", "-png", "-r", "80", str(pdf), str(outdir / (src.stem + "_p"))], check=True)
    n = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    print([l for l in n.splitlines() if l.startswith("Pages")])
