"""Read a PDF page that carries a real text layer (words, fonts, tables, rules, pictures)."""
from __future__ import annotations

import re
from typing import Callable, List, Optional

from PIL import Image

from .model import Box, Leader, PictureBox, RawPage, Rule, TableBox, Word

BOLD_RE = re.compile(r"bold|black|heavy|semibold|demi|ultra|extrab", re.I)
ITALIC_RE = re.compile(r"(?i:italic|oblique|slanted|kursiv)|-It$|[a-z]It$")
SERIF_RE = re.compile(
    r"times|serif|roman|georgia|garamond|cambria|minion|palatino|century|baskerville|charter|tinos|"
    r"libertin|caslon|didot|bodoni|bookman|utopia|gelasio|caladea|pagella|termes",
    re.I,
)
MONO_RE = re.compile(r"courier|mono|consol|typewriter|cousine|menlo|cursor", re.I)
LEADER_RE = re.compile(r"[.…·]{4,}|_{3,}|(?:\.\s){3,}\.?")


# Symbol / Wingdings code points commonly used as list bullets and tick boxes
_SYMBOLS = {
    0xB7: "\u2022", 0xA7: "\u25aa", 0x6E: "\u25a0", 0x71: "\u2751", 0x6F: "\u2610", 0xA8: "\u2610",
    0xD8: "\u27a2", 0xFC: "\u2713", 0xFE: "\u2612", 0x76: "\u2756", 0x2D: "\u2013", 0xE0: "\u2192",
    0x77: "\u25c6", 0x6C: "\u25cf", 0xA1: "\u25cb", 0x72: "\u2610", 0x78: "\u2612",
}


def font_family(fontname: str) -> str:
    name = fontname.split("+")[-1]
    if MONO_RE.search(name):
        return "mono"
    if re.search(r"sans", name, re.I):
        return "sans"
    if SERIF_RE.search(name):
        return "serif"
    return "sans"


def _is_leader_text(text: str) -> Optional[str]:
    t = text.replace(" ", "")
    if len(t) >= 4 and set(t) <= set(".…·"):
        return "dot"
    if len(t) >= 3 and set(t) <= set("_"):
        return "line"
    return None


def _split_word(w: dict) -> List[tuple]:
    """Split a pdfplumber word into ('text'|'dot'|'line', chars) pieces around runs of leader dots."""
    chars = w.get("chars") or []
    text = "".join(c["text"] for c in chars)
    if not chars or not LEADER_RE.search(text):
        return [("text", chars)]
    pieces: List[tuple] = []
    pos = 0
    for m in re.finditer(r"[.…·]{4,}|_{3,}", text):
        if m.start() > pos:
            pieces.append(("text", chars[pos : m.start()]))
        pieces.append(("line" if text[m.start()] == "_" else "dot", chars[m.start() : m.end()]))
        pos = m.end()
    if pos < len(chars):
        pieces.append(("text", chars[pos:]))
    return pieces


def extract_page(page, get_raster: Callable[[int], Image.Image]) -> RawPage:
    """`page` is a pdfplumber page; `get_raster(dpi)` renders it as an RGB image on demand."""
    raw = RawPage(width=float(page.width), height=float(page.height), scanned=False)

    try:
        words = page.extract_words(
            x_tolerance_ratio=0.2,
            y_tolerance=3,
            keep_blank_chars=False,
            use_text_flow=False,
            extra_attrs=["fontname", "size"],
            return_chars=True,
        )
    except TypeError:  # older pdfplumber without x_tolerance_ratio
        words = page.extract_words(
            x_tolerance=2, y_tolerance=3, keep_blank_chars=False, extra_attrs=["fontname", "size"], return_chars=True
        )

    # ---- words and dotted leaders written as characters
    pending: List[Word] = []
    for w in words:
        if not w.get("upright", True):
            continue
        for kind, chars in _split_word(w):
            if not chars:
                continue
            x0 = min(c["x0"] for c in chars)
            x1 = max(c["x1"] for c in chars)
            top = min(c["top"] for c in chars)
            bottom = max(c["bottom"] for c in chars)
            text = "".join(c["text"] for c in chars)
            if kind != "text" or _is_leader_text(text):
                style = kind if kind != "text" else _is_leader_text(text)
                size = float(chars[0].get("size") or (bottom - top))
                raw.leaders.append(Leader(x0=x0, x1=x1, y=bottom - 0.21 * size, style=style or "dot"))
                continue
            fontname = chars[0].get("fontname") or ""
            size = float(chars[0].get("size") or (bottom - top))
            if size <= 0.5 or not text.strip():
                continue
            # bullets set in Symbol / Wingdings come out as private-use characters
            if any(0xF000 <= ord(c) <= 0xF0FF or 0xE000 <= ord(c) <= 0xE0FF for c in text):
                text = "".join(_SYMBOLS.get(ord(c) & 0xFF, "\u2022") if 0xE000 <= ord(c) <= 0xF0FF else c for c in text)
            pending.append(
                Word(
                    text=text,
                    x0=x0,
                    x1=x1,
                    top=top,
                    bottom=bottom,
                    size=round(size * 2) / 2.0,
                    bold=bool(BOLD_RE.search(fontname)),
                    italic=bool(ITALIC_RE.search(fontname.split("+")[-1])),
                    family=font_family(fontname),
                )
            )

    # a change of font inside a word ("R" bold + "égime" regular) must not create a space
    pending.sort(key=lambda w: (round(w.cy / 2.0), w.x0))
    for prev, cur in zip(pending, pending[1:]):
        same_row = abs(prev.cy - cur.cy) < 0.4 * min(prev.height, cur.height)
        if same_row and -0.5 <= cur.x0 - prev.x1 < 0.09 * max(prev.size, cur.size):
            cur.glued = True
    raw.words = pending

    # merge leader fragments lying on the same row ("....." "....." or ". . . .")
    raw.leaders = _merge_leaders(raw.leaders)

    # ---- tables drawn with lines
    try:
        found = page.find_tables(
            table_settings={
                "vertical_strategy": "lines",
                "horizontal_strategy": "lines",
                "snap_tolerance": 3,
                "join_tolerance": 3,
                "intersection_tolerance": 4,
            }
        )
    except Exception:
        found = []
    for t in found:
        cells = [Box(c[0], c[1], c[2], c[3]) for c in t.cells if c]
        if not cells:
            continue
        x0, top, x1, bottom = t.bbox
        if (x1 - x0) < 12 or (bottom - top) < 8:
            continue
        raw.tables.append(TableBox(x0, top, x1, bottom, cells=cells, border=0.5))

    # ---- horizontal segments (underlines, rules, boxes drawn without a grid)
    segs = []
    for ln in page.lines:
        if abs(ln["top"] - ln["bottom"]) <= 1.5 and (ln["x1"] - ln["x0"]) >= 6:
            segs.append((ln["x0"], ln["x1"], (ln["top"] + ln["bottom"]) / 2.0, float(ln.get("linewidth") or 0.5)))
    for r in page.rects:
        h = r["bottom"] - r["top"]
        if h <= 1.8 and (r["x1"] - r["x0"]) >= 6:
            segs.append((r["x0"], r["x1"], (r["top"] + r["bottom"]) / 2.0, max(h, 0.4)))
    vsegs = []
    for ln in page.lines:
        if abs(ln["x1"] - ln["x0"]) <= 1.5 and (ln["bottom"] - ln["top"]) >= 6:
            vsegs.append(((ln["x0"] + ln["x1"]) / 2.0, ln["top"], ln["bottom"], float(ln.get("linewidth") or 0.5)))
    for r in page.rects:
        w = r["x1"] - r["x0"]
        if w <= 1.8 and (r["bottom"] - r["top"]) >= 6:
            vsegs.append(((r["x0"] + r["x1"]) / 2.0, r["top"], r["bottom"], max(w, 0.4)))

    # frames made of four separate strokes (e.g. a bordered title) become one-cell tables
    for box, border in _frames(segs, vsegs):
        if any(_overlap(box, t) > 0.6 for t in raw.tables):
            continue
        raw.tables.append(TableBox(box.x0, box.top, box.x1, box.bottom, cells=[box], border=border))

    for (x0, x1, y, lw) in segs:
        if any(t.contains((x0 + x1) / 2.0, y, pad=3) for t in raw.tables):
            continue
        under = [
            w
            for w in raw.words
            if w.top + 0.55 * w.height <= y <= w.bottom + 0.2 * w.height
            and min(w.x1, x1) - max(w.x0, x0) > 0.5 * w.width
        ]
        if under:
            for w in under:
                w.underline = True
        else:
            raw.rules.append(Rule(x0=x0, x1=x1, y=y, thickness=lw))

    # ---- pictures
    seen = set()
    for im in page.images:
        x0, top, x1, bottom = float(im["x0"]), float(im["top"]), float(im["x1"]), float(im["bottom"])
        x0, top = max(0.0, x0), max(0.0, top)
        x1, bottom = min(raw.width, x1), min(raw.height, bottom)
        if (x1 - x0) < 6 or (bottom - top) < 6:
            continue
        key = (round(x0), round(top), round(x1), round(bottom))
        if key in seen:
            continue
        seen.add(key)
        inside = sum(1 for w in raw.words if x0 <= (w.x0 + w.x1) / 2.0 <= x1 and top <= w.cy <= bottom)
        background = inside >= 2
        pic = PictureBox(x0, top, x1, bottom, image=None, background=background)
        if not background:
            dpi = 200
            raster = get_raster(dpi)
            k = dpi / 72.0
            crop = raster.crop((int(x0 * k), int(top * k), int(round(x1 * k)), int(round(bottom * k))))
            if crop.width < 4 or crop.height < 4:
                continue
            pic.image = crop
        raw.pictures.append(pic)
    return raw


def _overlap(a: Box, b: Box) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.bottom, b.bottom) - max(a.top, b.top)
    if w <= 0 or h <= 0:
        return 0.0
    return (w * h) / max(1e-6, min(a.width * a.height, b.width * b.height))


def _frames(hsegs, vsegs, tol: float = 4.0):
    """Find rectangles drawn as two horizontal + two vertical strokes."""
    out = []
    hs = sorted(hsegs, key=lambda s: s[2])
    for i, (ax0, ax1, ay, alw) in enumerate(hs):
        for (bx0, bx1, by, blw) in hs[i + 1 :]:
            if by - ay < 6:
                continue
            if abs(ax0 - bx0) > tol or abs(ax1 - bx1) > tol:
                continue
            left = [v for v in vsegs if abs(v[0] - ax0) <= tol and v[1] <= ay + tol and v[2] >= by - tol]
            right = [v for v in vsegs if abs(v[0] - ax1) <= tol and v[1] <= ay + tol and v[2] >= by - tol]
            if left and right:
                out.append((Box(min(ax0, bx0), ay, max(ax1, bx1), by), max(alw, blw, 0.5)))
                break
    return out


def _merge_leaders(leaders: List[Leader]) -> List[Leader]:
    leaders = sorted(leaders, key=lambda l: (round(l.y / 2.0), l.x0))
    out: List[Leader] = []
    for l in leaders:
        if out and abs(out[-1].y - l.y) < 2.5 and l.x0 - out[-1].x1 < 9 and out[-1].style == l.style:
            out[-1].x1 = max(out[-1].x1, l.x1)
        else:
            out.append(Leader(l.x0, l.x1, l.y, l.style))
    return [l for l in out if l.x1 - l.x0 >= 8]
