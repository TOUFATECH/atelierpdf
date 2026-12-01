"""Draws the site's icons and its sharing picture (run once; the results are in app/static/img).

    python3 tools/make_images.py [site name]
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

NAME = sys.argv[1] if len(sys.argv) > 1 else "AtelierPDF"
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "img")
INK, TEXT, PAPER, MARKER, LINE, WASH = "#1F3FA3", "#101B3B", "#FBFCFE", "#FFE45C", "#C9D3EA", "#EEF2FA"
BITTER = "/usr/share/fonts/truetype/google-fonts/ofl/bitter/Bitter[wght].ttf"
SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"


def font(size, bold=True):
    try:
        f = ImageFont.truetype(BITTER, size)
        try:
            f.set_variation_by_axes([700 if bold else 500])
        except Exception:
            pass
        return f
    except OSError:
        return ImageFont.truetype(SANS, size)


def sheet(draw, x, y, w, h, fold, stroke, fill="#FFFFFF", outline=INK):
    """A sheet of paper with a folded corner and two dotted lines."""
    body = [(x, y), (x + w - fold, y), (x + w, y + fold), (x + w, y + h), (x, y + h)]
    draw.polygon(body, fill=fill, outline=outline, width=stroke)
    draw.polygon([(x + w - fold, y), (x + w, y + fold), (x + w - fold, y + fold)], fill=MARKER, outline=outline, width=stroke)
    draw.line(body + [body[0]], fill=outline, width=stroke, joint="curve")
    step = max(3, w // 9)
    r = max(1, stroke // 2 + (1 if w > 60 else 0))
    for row in (0.56, 0.76):
        cy = y + h * row
        cx = x + w * 0.2
        while cx <= x + w * 0.8:
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=outline)
            cx += step


def icon(size, background=None, pad=0.14):
    scale = 4
    im = Image.new("RGBA", (size * scale, size * scale), background or (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = size * scale
    h = s * (1 - 2 * pad)
    w = h * 0.8
    sheet(d, (s - w) / 2, (s - h) / 2, w, h, fold=w * 0.32, stroke=max(2, int(s * 0.055)), outline=INK if not background else TEXT)
    return im.resize((size, size), Image.LANCZOS)


os.makedirs(OUT, exist_ok=True)
with open(os.path.join(OUT, "favicon.svg"), "w", encoding="utf-8") as fh:
    fh.write(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><path d="M5 2h15l8 8v20H5z" fill="#fff" stroke="#1F3FA3" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M20 2v8h8" fill="#FFE45C" stroke="#1F3FA3" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M10 18h13M10 24h13" stroke="#1F3FA3" stroke-width="2.4" stroke-dasharray="0.1 4.2" stroke-linecap="round"/></svg>\n'
    )
icon(64).save(os.path.join(OUT, "favicon.ico"), sizes=[(16, 16), (32, 32), (48, 48)])
icon(180, background=PAPER, pad=0.2).convert("RGB").save(os.path.join(OUT, "apple-touch-icon.png"), optimize=True)

# ---- sharing picture (1200 x 630)
W, H = 1200, 630
im = Image.new("RGB", (W, H), PAPER)
d = ImageDraw.Draw(im)
d.rectangle([0, 0, W, 14], fill=INK)
sheet(d, 80, 86, 62, 78, fold=20, stroke=5)
d.text((164, 96), NAME, font=font(54), fill=TEXT)
y = 222
for line in ("Convertir un document", "en ligne, sans inscription"):
    d.text((80, y), line, font=font(74), fill=TEXT)
    y += 92
y += 34
f = font(40)
for left, right in (("PDF", "Word"), ("Scan", "Word"), ("Word", "PDF")):
    pass
x = 80
for left, right in (("PDF", "Word"), ("Image", "PDF"), ("Excel", "PDF")):
    d.text((x, y), left, font=f, fill=TEXT)
    lw = d.textlength(left, font=f)
    dots_from, dots_to = x + lw + 16, x + lw + 16 + 110
    cx = dots_from
    while cx <= dots_to:
        d.ellipse([cx - 3, y + 34, cx + 3, y + 40], fill=INK)
        cx += 14
    d.text((dots_to + 16, y), right, font=f, fill=INK)
    x = dots_to + 16 + d.textlength(right, font=f) + 70
d.rectangle([80, H - 78, 80 + 520, H - 34], fill=MARKER)
d.text((92, H - 76), "Fichiers supprimés après la conversion", font=ImageFont.truetype(SANS, 28), fill=TEXT)
im.save(os.path.join(OUT, "partage.png"), optimize=True)
print("images écrites dans", OUT, os.listdir(OUT))
