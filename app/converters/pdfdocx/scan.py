"""Read a scanned page or a photo of a document.

OCR alone is not enough to rebuild a document: table borders and rows of fill-in dots confuse
it, and logos or stamps come out as garbage text. So the page is first cleaned and analysed:

1. flatten the lighting and straighten the page;
2. find ruled lines, and from them tables / frames, underlines and rules;
3. find rows of dots meant to be written on ("Nom : ..........");
4. erase lines and dots, run OCR on what is left;
5. whatever ink the OCR could not read (logo, stamp, signature) becomes a picture.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
import pytesseract
from PIL import Image

from .model import Box, Leader, PictureBox, RawPage, Rule, TableBox, Word

# letters whose ink reaches the cap height (the dot of i and j counts) / goes below the baseline
ASCENDERS = set("bdfhkltijABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789ÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŒ!?%&()[]/\"'«»éèêëàâîïôöùûü€$#@")
DESCENDERS = set("gjpqyQç,;()[]/")
CHECKBOX = "\u2610"


# ------------------------------------------------------------------ image preparation
def _flatten(gray: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Divide by an estimate of the bare paper so shadows and tinted backgrounds turn white."""
    scale = 0.25
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    k = max(15, int(small.shape[1] * 0.06)) | 1
    paper = cv2.morphologyEx(small, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    paper = cv2.GaussianBlur(paper, (0, 0), k / 2.0)
    paper = cv2.resize(paper, (gray.shape[1], gray.shape[0]), interpolation=cv2.INTER_LINEAR)
    flat = gray.astype(np.float32) * 255.0 / np.maximum(paper.astype(np.float32), 1.0)
    return np.clip(flat, 0, 255).astype(np.uint8), paper


def _binarise(flat: np.ndarray) -> np.ndarray:
    blur = cv2.GaussianBlur(flat, (3, 3), 0)
    thr, _ = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = float(min(max(thr, 110.0), 200.0))  # never let a pale tint count as ink
    return (blur < thr).astype(np.uint8)


def _skew_angle(ink: np.ndarray) -> float:
    """Angle (degrees) that makes text rows sharpest, searched within +/- 4 degrees."""
    h, w = ink.shape
    s = 900.0 / max(h, w)
    small = cv2.resize(ink * 255, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    small = (small > 60).astype(np.uint8)
    sh, sw = small.shape
    if small.sum() < 200:
        return 0.0

    def score(a: float) -> float:
        m = cv2.getRotationMatrix2D((sw / 2.0, sh / 2.0), a, 1.0)
        r = cv2.warpAffine(small, m, (sw, sh), flags=cv2.INTER_NEAREST)
        p = r.sum(axis=1).astype(np.float64)
        return float(((p[1:] - p[:-1]) ** 2).sum())

    base = score(0.0)
    best = max(np.arange(-4.0, 4.01, 0.5), key=score)
    best = max(np.arange(best - 0.5, best + 0.51, 0.1), key=score)
    if abs(best) < 0.15 or score(best) < 1.04 * base:
        return 0.0
    return float(best)


def _rotate(img: np.ndarray, angle: float, white) -> np.ndarray:
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    return cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=white)


# ------------------------------------------------------------------------- ruled lines
def _line_components(mask: np.ndarray, horizontal: bool, dpi: float) -> List[Tuple[int, int, int, int]]:
    tmax = max(4, int(0.045 * dpi))        # thickest stroke still called a line (~1.1 mm)
    lmin = int(0.2 * dpi)                  # shortest line (~5 mm)
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        length, thick = (w, h) if horizontal else (h, w)
        if length < lmin or thick > tmax:
            continue
        if length / max(thick, 1) < (8 if horizontal else 12):
            continue
        out.append((int(x), int(y), int(x + w), int(y + h)))
    return out


def _find_lines(ink: np.ndarray, dpi: float):
    span = max(24, int(0.17 * dpi))
    hmask = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (span, 1)))
    vmask = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, span)))
    hlines = _line_components(hmask, True, dpi)
    vlines = _line_components(vmask, False, dpi)
    return hlines, vlines


def _is_glyph_part(ink: np.ndarray, line) -> bool:
    """True when a short horizontal run of ink is really a row of serifs or the bar of a big
    letter: ink then rises from it (or hangs under it) along much of its length. A drawn rule
    or an underline is touched only here and there, by descenders."""
    x0, y0, x1, y1 = line
    h = ink.shape[0]
    above = (ink[max(0, y0 - 2), x0:x1] > 0) & (ink[max(0, y0 - 4), x0:x1] > 0)
    below = (ink[min(h - 1, y1 + 1), x0:x1] > 0) & (ink[min(h - 1, y1 + 3), x0:x1] > 0)
    return bool(above.mean() > 0.28 or below.mean() > 0.28)


def _find_tables(shape, hlines, vlines, dpi: float):
    """Group crossing lines into grids and return (tables, used_h, used_v)."""
    h, w = shape
    mask = np.zeros((h, w), np.uint8)
    for (x0, y0, x1, y1) in hlines + vlines:
        mask[y0:y1, x0:x1] = 1
    joined = cv2.dilate(mask, np.ones((7, 7), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(joined, 8)
    tables: List[TableBox] = []
    used_h, used_v = set(), set()
    k = 72.0 / dpi
    for i in range(1, n):
        x, y, bw, bh, _ = stats[i]
        hs = [j for j, l in enumerate(hlines) if lab[(l[1] + l[3]) // 2, (l[0] + l[2]) // 2] == i]
        vs = [j for j, l in enumerate(vlines) if lab[(l[1] + l[3]) // 2, (l[0] + l[2]) // 2] == i]
        if len(hs) < 2 or len(vs) < 2:
            continue
        pad = 6
        x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(w, x + bw + pad), min(h, y + bh + pad)
        sub = cv2.dilate(mask[y0:y1, x0:x1], np.ones((5, 5), np.uint8))
        n2, lab2, st2, _ = cv2.connectedComponentsWithStats((sub == 0).astype(np.uint8), 4)
        cells: List[Box] = []
        thick = []
        for c in range(1, n2):
            cx, cy, cw, ch, area = st2[c]
            if cx == 0 or cy == 0 or cx + cw >= sub.shape[1] or cy + ch >= sub.shape[0]:
                continue  # touches the outside: not enclosed
            if cw < 0.06 * dpi or ch < 0.05 * dpi or area < 0.8 * cw * ch:
                continue
            # grow back by the 2 px eaten by the dilation, so cells meet at the line centre
            cells.append(Box((x0 + cx - 2) * k, (y0 + cy - 2) * k, (x0 + cx + cw + 2) * k, (y0 + cy + ch + 2) * k))
        if not cells:
            continue
        for j in hs:
            used_h.add(j)
            thick.append(hlines[j][3] - hlines[j][1])
        for j in vs:
            used_v.add(j)
        border = float(np.median(thick)) * k if thick else 0.5
        tb = TableBox(
            min(c.x0 for c in cells),
            min(c.top for c in cells),
            max(c.x1 for c in cells),
            max(c.bottom for c in cells),
            cells=cells,
            border=min(max(round(border * 4) / 4.0, 0.5), 2.25),
        )
        tables.append(tb)
    return tables, used_h, used_v


# ------------------------------------------------------------------- dotted fill-in rows
def _find_dot_leaders(ink: np.ndarray, dpi: float):
    """Rows of small, evenly spaced dots. Returns (leaders in px, mask of the dots)."""
    n, lab, stats, cents = cv2.connectedComponentsWithStats(ink, 8)
    dmax = max(4, int(0.04 * dpi))
    ok = (
        (stats[:, cv2.CC_STAT_WIDTH] >= 2)
        & (stats[:, cv2.CC_STAT_WIDTH] <= dmax)
        & (stats[:, cv2.CC_STAT_HEIGHT] >= 2)
        & (stats[:, cv2.CC_STAT_HEIGHT] <= dmax)
        & (stats[:, cv2.CC_STAT_AREA] >= 0.45 * stats[:, cv2.CC_STAT_WIDTH] * stats[:, cv2.CC_STAT_HEIGHT])
    )
    ok[0] = False
    idx = np.where(ok)[0]
    if len(idx) < 5:
        return [], np.zeros_like(ink)
    cx, cy = cents[idx, 0], cents[idx, 1]
    order = np.argsort(cy)
    idx, cx, cy = idx[order], cx[order], cy[order]

    tol = max(2.0, dmax / 3.0)
    gmax = 0.11 * dpi
    rows: List[List[int]] = []
    cur = [0]
    for i in range(1, len(idx)):
        if cy[i] - cy[cur[0]] <= tol:
            cur.append(i)
        else:
            rows.append(cur)
            cur = [i]
    rows.append(cur)

    runs = []  # (row_y, [positions])
    for row in rows:
        if len(row) < 5:
            continue
        row = sorted(row, key=lambda i: cx[i])
        start = 0
        for a in range(1, len(row) + 1):
            if a == len(row) or cx[row[a]] - cx[row[a - 1]] > gmax:
                seg = row[start:a]
                start = a
                if len(seg) < 5:
                    continue
                gaps = np.diff([cx[i] for i in seg])
                g = float(np.median(gaps))
                regular = np.mean((gaps > 0.5 * g) & (gaps < 1.8 * g)) >= 0.7
                if not regular or cx[seg[-1]] - cx[seg[0]] < 0.2 * dpi:
                    continue
                runs.append((float(np.mean([cy[i] for i in seg])), seg, g))

    # a halftone screen (logo, photo) is also made of dots, but they come in stacked rows
    keep = []
    for (ry, seg, g) in runs:
        xa, xb = cx[seg[0]], cx[seg[-1]]
        near = np.sum((cx >= xa) & (cx <= xb) & (np.abs(cy - ry) > tol) & (np.abs(cy - ry) <= 2.2 * g))
        if near <= 0.5 * len(seg):
            keep.append((ry, seg, g))

    lut = np.zeros(n, bool)
    leaders = []
    for (ry, seg, g) in keep:
        first = seg[0]
        above = (np.abs(cx - cx[first]) <= 2.5) & (cy[first] - cy >= 0.035 * dpi) & (cy[first] - cy <= 0.12 * dpi)
        if above.any() and len(seg) > 5:
            seg = seg[1:]
        lut[idx[seg]] = True
        st = stats[idx[seg]]
        x0 = float(st[:, cv2.CC_STAT_LEFT].min())
        x1 = float((st[:, cv2.CC_STAT_LEFT] + st[:, cv2.CC_STAT_WIDTH]).max())
        yb = float(np.median(st[:, cv2.CC_STAT_TOP] + st[:, cv2.CC_STAT_HEIGHT]))
        leaders.append([x0, x1, yb])
    # join pieces of one row (the dot spacing often changes along a hand-typed row)
    leaders.sort(key=lambda l: (round(l[2] / (2 * tol)), l[0]))
    merged: List[List[float]] = []
    for l in leaders:
        if merged and abs(merged[-1][2] - l[2]) <= 2 * tol and l[0] - merged[-1][1] <= 2.5 * gmax:
            merged[-1][1] = max(merged[-1][1], l[1])
        else:
            merged.append(l)
    return merged, lut[lab].astype(np.uint8)


# ----------------------------------------------------------------------------- OCR
def _stroke_width(crop: np.ndarray) -> float:
    """Typical stroke width in pixels (from the distance to the nearest paper pixel)."""
    if crop.size == 0 or crop.sum() < 6:
        return 0.0
    padded = cv2.copyMakeBorder(crop, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    dist = cv2.distanceTransform(padded, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    vals = dist[padded > 0]
    if len(vals) == 0:
        return 0.0
    top = vals[vals >= np.percentile(vals, 75)]
    return float(2.0 * top.mean())


def _slant(crop: np.ndarray) -> float:
    """> 1 when the strokes of a word lean to the right (italics), < 1 for upright text.

    The word is un-slanted by 11 and 15 degrees: for italics that makes the strokes vertical
    and the column profile sharper, for upright text it blurs it."""
    h, w = crop.shape
    if h < 8 or w < 8:
        return 0.0

    def score(shear: float) -> float:
        m = np.float32([[1, shear, -shear * h / 2.0], [0, 1, 0]])
        r = cv2.warpAffine(crop * 255, m, (w + int(abs(shear) * h) + 2, h), flags=cv2.INTER_LINEAR)
        p = r.sum(axis=0).astype(np.float64)
        return float((p ** 2).sum())

    base = score(0.0)
    return max(score(0.2), score(0.27)) / base if base > 0 else 0.0


def _em_factor(text: str) -> float:
    """Share of the font size covered by the ink of this word (cap height, x-height...)."""
    asc = any(c in ASCENDERS for c in text)
    desc = any(c in DESCENDERS for c in text)
    if asc and desc:
        return 0.92
    if asc:
        return 0.72
    if desc:
        return 0.73
    return 0.52


def _word_em(wd: dict, dpi: float) -> float:
    """Font size in pixels suggested by the ink height of one word."""
    return max(4.0, (wd["y1"] - wd["y0"]) - 0.002 * dpi) / _em_factor(wd["text"])


def _read_words(image: np.ndarray, langs: str, psm: int = 3, offset=(0, 0), scale: float = 1.0) -> List[dict]:
    pil = Image.fromarray(image)
    data = None
    for lang in (langs, "fra+eng", "eng"):
        try:
            data = pytesseract.image_to_data(
                pil, lang=lang, config=f"--oem 1 --psm {psm}", output_type=pytesseract.Output.DICT
            )
            break
        except pytesseract.TesseractError:
            continue
    if data is None:
        raise RuntimeError("La reconnaissance de texte (OCR) n'est pas disponible sur ce serveur.")
    out = []
    for i, text in enumerate(data["text"]):
        text = (text or "").strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        x, y, bw, bh = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        if bw <= 1 or bh <= 1 or conf < 20:
            continue
        out.append(
            {
                "text": text,
                "conf": conf,
                "x0": int(round(x / scale)) + offset[0],
                "y0": int(round(y / scale)) + offset[1],
                "x1": int(round((x + bw) / scale)) + offset[0],
                "y1": int(round((y + bh) / scale)) + offset[1],
                "line": (data["block_num"][i], data["par_num"][i], data["line_num"][i]),
            }
        )
    return out


def _reread_weak_lines(words: List[dict], image: np.ndarray, langs: str, dpi: float) -> List[dict]:
    """Second look at the lines the first pass was unsure about, one line at a time."""
    by_line: Dict[tuple, List[dict]] = {}
    for wd in words:
        by_line.setdefault(wd["line"], []).append(wd)
    h, w = image.shape[:2]
    out: List[dict] = []
    budget = 40
    serial = 0
    for key, lw in by_line.items():
        conf = float(np.mean([wd["conf"] for wd in lw]))
        em = float(np.median([_word_em(wd, dpi) for wd in lw]))
        if conf >= 78 or budget <= 0 or sum(len(wd["text"]) for wd in lw) < 3:
            out.extend(lw)
            continue
        budget -= 1
        pad = int(0.35 * em) + 4
        x0, y0 = max(0, min(wd["x0"] for wd in lw) - pad), max(0, min(wd["y0"] for wd in lw) - pad)
        x1, y1 = min(w, max(wd["x1"] for wd in lw) + pad), min(h, max(wd["y1"] for wd in lw) + pad)
        crop = image[y0:y1, x0:x1]
        scale = float(min(3.0, max(1.0, 56.0 / max(em, 1.0))))
        if scale > 1.05:
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        else:
            scale = 1.0
        crop = cv2.copyMakeBorder(crop, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        try:
            again = _read_words(crop, langs, psm=7, offset=(x0 - int(12 / scale), y0 - int(12 / scale)), scale=scale)
        except RuntimeError:
            again = []
        old_chars = sum(len(wd["text"]) for wd in lw)
        new_chars = sum(len(wd["text"]) for wd in again)
        old_span = max(wd["x1"] for wd in lw) - min(wd["x0"] for wd in lw)
        new_span = (max(wd["x1"] for wd in again) - min(wd["x0"] for wd in again)) if again else 0
        complete = new_chars >= 0.9 * old_chars and new_span >= 0.9 * old_span and len(again) >= len(lw) - 1
        if again and complete and float(np.mean([wd["conf"] for wd in again])) >= conf + 5:
            serial += 1
            for wd in again:
                wd["line"] = ("r", serial, 0)
            out.extend(again)
        else:
            out.extend(lw)
    return out


# ---------------------------------------------------------------------------- main
def _erase_lines(target: np.ndarray, ink: np.ndarray, lines, keep_crossings: bool, value: int, grow: int = 3) -> None:
    """Paint ruled lines out of `target`. With keep_crossings, strokes that cross the line
    (descenders of underlined words: g, p, y) are left in place so they stay readable."""
    h, w = ink.shape
    for (x0, y0, x1, y1) in lines:
        ya, yb = max(0, y0 - grow), min(h, y1 + grow)
        if not keep_crossings or ya < 2 or yb > h - 2:
            target[ya:yb, x0:x1] = value
            continue
        # a descender reaching the line (g, p, y) keeps its columns, so the letter stays whole
        touch = (ink[max(0, y0 - 1), x0:x1] > 0) | (ink[max(0, y0 - 2), x0:x1] > 0)
        if touch.any():
            touch = cv2.dilate(touch.astype(np.uint8)[None, :], np.ones((1, 3), np.uint8))[0] > 0
        cols = np.where(~touch)[0] + x0
        target[ya:yb, cols] = value


def _recover_missed_words(words: List[dict], work: np.ndarray, image: np.ndarray, langs: str, dpi: float) -> List[dict]:
    """The page-level OCR sometimes skips a word in the middle of a line (an e-mail address,
    a word with an apostrophe...). Ink of text height left unread between two read words is
    read again on its own."""
    if not words:
        return words
    h, w = work.shape
    body_em = float(np.median([_word_em(wd, dpi) for wd in words if wd["conf"] >= 60] or [0.16 * dpi]))
    covered = np.zeros_like(work)
    for wd in words:
        covered[max(0, wd["y0"] - 2) : wd["y1"] + 2, max(0, wd["x0"] - 2) : wd["x1"] + 2] = 1
    resid = work.copy()
    resid[covered > 0] = 0
    kx = max(3, int(0.35 * body_em)) | 1
    blob = cv2.morphologyEx(resid, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (kx, 3)))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(blob, 8)
    found: List[dict] = []
    budget = 25
    order = sorted(range(1, n), key=lambda i: -int(stats[i, cv2.CC_STAT_AREA]))
    for i in order:
        if budget <= 0:
            break
        x, y, bw, bh, area = (int(v) for v in stats[i])
        if not (0.28 * body_em <= bh <= 1.6 * body_em) or bw < 0.6 * body_em or bw > 0.6 * w:
            continue
        if int(resid[y : y + bh, x : x + bw].sum()) < 0.04 * body_em * body_em:
            continue
        # it must belong to the text: a read word beside it on the same line, or right above /
        # below it (a short last line of a paragraph)
        on_line = False
        for wd in words:
            ov = min(y + bh, wd["y1"]) - max(y, wd["y0"])
            gap = max(wd["x0"] - (x + bw), x - wd["x1"])
            if ov >= 0.5 * min(bh, wd["y1"] - wd["y0"]) and gap <= 3.0 * body_em:
                on_line = True
                break
            vgap = max(wd["y0"] - (y + bh), y - wd["y1"])
            hov = min(x + bw, wd["x1"]) - max(x, wd["x0"])
            if 0 <= vgap <= 1.1 * body_em and hov > 0 and abs((wd["y1"] - wd["y0"]) - bh) <= 0.6 * body_em:
                on_line = True
                break
        if not on_line:
            continue
        budget -= 1
        pad = int(0.3 * bh) + 4
        x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(w, x + bw + pad), min(h, y + bh + pad)
        crop = image[y0:y1, x0:x1].copy()
        # hide neighbours that poke into the crop
        crop[covered[y0:y1, x0:x1] > 0] = 255
        em = bh / 0.9
        scale = float(min(3.0, max(1.0, 56.0 / max(em, 1.0))))
        if scale > 1.05:
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        else:
            scale = 1.0
        crop = cv2.copyMakeBorder(crop, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        try:
            again = _read_words(crop, langs, psm=7, offset=(x0 - int(12 / scale), y0 - int(12 / scale)), scale=scale)
        except RuntimeError:
            break
        for k, wd in enumerate(again):
            # an unsure reading is still better than a hole in the sentence
            if wd["conf"] >= 35 and sum(c.isalnum() for c in wd["text"]) >= 2:
                wd["line"] = ("m", i, 0)
                found.append(wd)
    return words + found


def _drop_duplicates(words: List[dict]) -> List[dict]:
    """When two words claim the same place, keep the one read with more confidence."""
    words = sorted(words, key=lambda wd: -wd["conf"])
    kept: List[dict] = []
    for wd in words:
        area = max(1, (wd["x1"] - wd["x0"]) * (wd["y1"] - wd["y0"]))
        clash = False
        for o in kept:
            ow = min(wd["x1"], o["x1"]) - max(wd["x0"], o["x0"])
            oh = min(wd["y1"], o["y1"]) - max(wd["y0"], o["y0"])
            if ow > 0 and oh > 0 and ow * oh > 0.5 * min(area, (o["x1"] - o["x0"]) * (o["y1"] - o["y0"])):
                clash = True
                break
        if not clash:
            kept.append(wd)
    return kept


def _tighten(wd: dict, ink: np.ndarray) -> None:
    """Shrink an OCR word box to the ink it contains (boxes sometimes swallow line residue)."""
    crop = ink[wd["y0"] : wd["y1"], wd["x0"] : wd["x1"]]
    if crop.size == 0:
        return
    rows = np.where(crop.sum(axis=1) >= 2)[0]
    cols = np.where(crop.any(axis=0))[0]
    if len(rows) >= 3 and len(cols) >= 2:
        wd["y1"] = wd["y0"] + int(rows[-1]) + 1
        wd["y0"] = wd["y0"] + int(rows[0])
        wd["x1"] = wd["x0"] + int(cols[-1]) + 1
        wd["x0"] = wd["x0"] + int(cols[0])


def _looks_like_checkbox(crop: np.ndarray) -> bool:
    """A small square outline: four straight sides, square corners (unlike O, D or 0)."""
    h, w = crop.shape
    if h < 8 or w < 8 or not (0.8 <= w / h <= 1.25):
        return False
    t = max(1, min(h, w) // 8)
    sides = [crop[:t + 1].max(axis=0), crop[-t - 1:].max(axis=0), crop[:, :t + 1].max(axis=1), crop[:, -t - 1:].max(axis=1)]
    if min(float(sd.mean()) for sd in sides) < 0.88:
        return False
    c = max(2, min(h, w) // 5)
    corners = [crop[:c, :c], crop[:c, -c:], crop[-c:, :c], crop[-c:, -c:]]
    if min(float(k.mean()) for k in corners) < 0.25:
        return False
    # the outline must be thin: a little way in from the edge, the square ring is mostly empty
    # (a bold "n" or "H" passes the tests above, but its stems are thick)
    d = max(2, min(h, w) // 5)
    ring = np.concatenate([crop[d, d : w - d], crop[h - d - 1, d : w - d], crop[d : h - d, d], crop[d : h - d, w - d - 1]])
    if ring.size == 0 or float(ring.mean()) > 0.42:
        return False
    return float(crop.mean()) < 0.62


def _find_checkboxes(ink: np.ndarray, dpi: float) -> List[Tuple[int, int, int, int, bool]]:
    """(x0, y0, x1, y1, ticked) for every tick box on the page."""
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    lo, hi = 0.075 * dpi, 0.24 * dpi
    out = []
    for i in range(1, n):
        x, y, bw, bh, area = (int(v) for v in stats[i])
        if not (lo <= bw <= hi and lo <= bh <= hi):
            continue
        crop = (lab[y : y + bh, x : x + bw] == i).astype(np.uint8)
        if _looks_like_checkbox(crop):
            t = max(1, min(bw, bh) // 8)
            inner = ink[y + 2 * t + 1 : y + bh - 2 * t - 1, x + 2 * t + 1 : x + bw - 2 * t - 1]
            out.append((x, y, x + bw, y + bh, bool(inner.size and inner.mean() > 0.12)))
    return out


def extract_scan(rgb: np.ndarray, dpi: float, langs: str = "fra+eng") -> RawPage:
    """`rgb` is the page as an RGB uint8 array at `dpi` dots per inch."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    flat, paper = _flatten(gray)
    ink = _binarise(flat)

    angle = _skew_angle(ink)
    if angle:
        rgb = _rotate(rgb, angle, (255, 255, 255))
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        flat, paper = _flatten(gray)
        ink = _binarise(flat)

    h, w = ink.shape
    k = 72.0 / dpi
    raw = RawPage(width=w * k, height=h * k, scanned=True)

    # paper-white version of the page, used to cut pictures out
    gain = 255.0 / np.maximum(paper.astype(np.float32), 1.0)
    clean_rgb = np.clip(rgb.astype(np.float32) * gain[..., None] * 1.03, 0, 255).astype(np.uint8)

    # ---- ruled lines, tables
    hlines, vlines = _find_lines(ink, dpi)
    tables, used_h, used_v = _find_tables(ink.shape, hlines, vlines, dpi)
    table_h = [l for j, l in enumerate(hlines) if j in used_h]
    free_h = [
        l
        for j, l in enumerate(hlines)
        if j not in used_h and not ((l[2] - l[0]) < 0.6 * dpi and _is_glyph_part(ink, l))
    ]

    work = ink.copy()                       # ink still to be explained
    ocr_img = flat.copy()                   # what the OCR will look at
    g = max(3, int(round(0.015 * dpi)))
    _erase_lines(work, ink, table_h, False, 0, grow=g)
    _erase_lines(ocr_img, ink, table_h, False, 255, grow=g + 1)
    _erase_lines(work, ink, free_h, True, 0, grow=max(2, g - 1))
    _erase_lines(ocr_img, ink, free_h, True, 255, grow=max(2, g - 1))
    for (x0, y0, x1, y1) in vlines:
        work[y0:y1, max(0, x0 - g) : x1 + g] = 0
        ocr_img[y0:y1, max(0, x0 - g - 1) : x1 + g + 1] = 255

    # ---- tick boxes
    tick_boxes = _find_checkboxes(work, dpi)
    for (x0, y0, x1, y1, _t) in tick_boxes:
        work[y0:y1, x0:x1] = 0
        ocr_img[max(0, y0 - 2) : y1 + 2, max(0, x0 - 2) : x1 + 2] = 255

    # ---- dotted leaders
    dot_rows, dot_mask = _find_dot_leaders(work, dpi)
    work[dot_mask > 0] = 0
    ocr_img[cv2.dilate(dot_mask, np.ones((3, 3), np.uint8)) > 0] = 255

    # ---- OCR
    words = _read_words(ocr_img, langs, psm=3)
    words = [wd for wd in words if (wd["y1"] - wd["y0"]) <= 0.2 * h and (wd["x1"] - wd["x0"]) <= 0.98 * w]
    words = _reread_weak_lines(words, ocr_img, langs, dpi)
    words = _recover_missed_words(words, work, ocr_img, langs, dpi)
    words = _drop_duplicates(words)
    kept = []
    for wd in words:
        alnum = sum(c.isalnum() for c in wd["text"])
        if alnum == 0 and (wd["conf"] < 50 or wd["text"] in "|~_=^`°*"):
            continue
        _tighten(wd, work)
        wd["em"] = _word_em(wd, dpi)
        wd["sw"] = _stroke_width(work[wd["y0"] : wd["y1"], wd["x0"] : wd["x1"]])
        wd["slant"] = _slant(work[wd["y0"] : wd["y1"], wd["x0"] : wd["x1"]]) if alnum >= 3 else 0.0
        kept.append(wd)
    words = kept

    good = [wd for wd in words if wd["conf"] >= 70 and sum(c.isalnum() for c in wd["text"]) >= 3]
    body_em = float(np.median([wd["em"] for wd in good])) if good else 0.16 * dpi
    blur = 0.005 * dpi
    for wd in words:
        wd["nsw"] = max(0.0, wd["sw"] - blur) / wd["em"]
    body_sw = float(np.median([wd["nsw"] for wd in good])) if good else 0.08

    def trusted(wd) -> bool:
        """A word we believe is real text (and not OCR noise read off a logo)."""
        rel = wd["em"] / body_em
        sw = wd["nsw"] / body_sw if body_sw else 1.0
        if wd["conf"] < 55 or rel > 2.6:
            return False
        if rel < 0.62 and wd["conf"] < 80:
            return False
        return 0.4 <= sw <= 2.6

    # ---- pictures = ink the OCR could not explain
    covered = np.zeros_like(ink)
    for wd in words:
        if trusted(wd):
            covered[max(0, wd["y0"] - 2) : wd["y1"] + 2, max(0, wd["x0"] - 2) : wd["x1"] + 2] = 1
    kk = int(0.06 * dpi) | 1
    closer = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kk, kk))

    def candidates(mask: np.ndarray, min_w: float, min_h: float, min_ink: float) -> List[List[int]]:
        blob = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, closer)
        n, lab, stats, _ = cv2.connectedComponentsWithStats(blob, 8)
        out: List[List[int]] = []
        for i in range(1, n):
            x, y, bw, bh, _ = stats[i]
            if bw < min_w or bh < min_h:
                continue
            inkpx = int(mask[y : y + bh, x : x + bw][lab[y : y + bh, x : x + bw] == i].sum())
            if inkpx < min_ink:
                continue
            if (x <= 2 or y <= 2 or x + bw >= w - 2 or y + bh >= h - 2) and max(bw, bh) / max(1, min(bw, bh)) > 12:
                continue  # scanner edge shadow
            out.append([int(x), int(y), int(x + bw), int(y + bh), inkpx])
        return out

    resid = work.copy()
    resid[covered > 0] = 0
    cands = candidates(resid, 0.07 * dpi, 0.03 * dpi, 0.0007 * dpi * dpi)
    # A logo is one blob of ink of which little was read as text. Taking the whole blob keeps
    # the lettering that belongs to it, even where the OCR happened to read a word.
    blob_all = cv2.morphologyEx(work, cv2.MORPH_CLOSE, closer)
    nb, lab_b, st_b, _ = cv2.connectedComponentsWithStats(blob_all, 8)
    for i in range(1, nb):
        x, y, bw, bh, _ = st_b[i]
        if bw < 0.2 * dpi or bh < 0.16 * dpi or bw > 0.7 * w or bh > 0.5 * h:
            continue
        sel = lab_b[y : y + bh, x : x + bw] == i
        total = int(work[y : y + bh, x : x + bw][sel].sum())
        if total < 0.012 * dpi * dpi:
            continue
        read = int((work[y : y + bh, x : x + bw] & covered[y : y + bh, x : x + bw])[sel].sum())
        if read < 0.45 * total:
            cands.append([int(x), int(y), int(x + bw), int(y + bh), total - read])
    # pale ink (light grey logos, faint stamps) only ever extends a picture found in solid ink
    pale = ((flat < 232) & (ink == 0)).astype(np.uint8)
    pale[covered > 0] = 0
    pale[cv2.dilate(((work == 0) & (ink > 0)).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0] = 0
    pale = cv2.morphologyEx(pale, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    pale_cands = candidates(pale, 0.07 * dpi, 0.05 * dpi, 0.002 * dpi * dpi)

    def near(a, b, gx, gy) -> bool:
        return not (a[2] + gx < b[0] or b[2] + gx < a[0] or a[3] + gy < b[1] or b[3] + gy < a[1])

    def joinable(a, b) -> bool:
        ov = min(a[3], b[3]) - max(a[1], b[1])
        return near(a, b, 0.08 * dpi, 0.08 * dpi) or (
            near(a, b, 0.45 * dpi, 0) and ov >= 0.4 * min(a[3] - a[1], b[3] - b[1])
        )

    def merge_all(boxes):
        changed = True
        while changed:
            changed = False
            for i in range(len(boxes)):
                for j in range(i + 1, len(boxes)):
                    a, b = boxes[i], boxes[j]
                    if joinable(a, b):
                        boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4]]
                        del boxes[j]
                        changed = True
                        break
                if changed:
                    break
        return boxes

    def strong(p) -> bool:
        return (p[2] - p[0]) >= 0.2 * dpi and (p[3] - p[1]) >= 0.16 * dpi and p[4] >= 0.012 * dpi * dpi

    pics = merge_all(cands)

    # lettering glued to a picture belongs to it: big wordmarks, tiny captions, unreadable bits
    for wd in words:
        wd["pic"] = None
    for _ in range(5):
        grown = False
        for p in pics:
            if not strong(p):
                continue
            for q in list(pale_cands):
                if joinable(p, q):
                    p[0], p[1], p[2], p[3] = min(p[0], q[0]), min(p[1], q[1]), max(p[2], q[2]), max(p[3], q[3])
                    pale_cands.remove(q)
                    grown = True
            for wd in words:
                if wd["pic"] is not None:
                    continue
                wh = wd["y1"] - wd["y0"]
                cx, cy = (wd["x0"] + wd["x1"]) / 2, (wd["y0"] + wd["y1"]) / 2
                inside = p[0] <= cx <= p[2] and p[1] <= cy <= p[3]
                vov = min(p[3], wd["y1"]) - max(p[1], wd["y0"])
                hgap = max(wd["x0"] - p[2], p[0] - wd["x1"], 0)
                odd = wd["em"] >= 1.7 * body_em or wd["em"] <= 0.62 * body_em or not trusted(wd)
                if inside or (odd and vov >= 0.4 * wh and hgap <= 0.3 * dpi):
                    wd["pic"] = id(p)
                    if not inside:
                        p[0], p[1] = min(p[0], wd["x0"]), min(p[1], wd["y0"])
                        p[2], p[3] = max(p[2], wd["x1"]), max(p[3], wd["y1"])
                        grown = True
        before = [id(p) for p in pics]
        ids = {id(p): p for p in pics}
        pics = merge_all(pics)
        if len(pics) != len(before):
            # boxes were merged in place: re-attach words to whichever picture now contains them
            for wd in words:
                if wd["pic"] is not None:
                    cx, cy = (wd["x0"] + wd["x1"]) / 2, (wd["y0"] + wd["y1"]) / 2
                    owner = next((q for q in pics if q[0] <= cx <= q[2] and q[1] <= cy <= q[3]), None)
                    wd["pic"] = id(owner) if owner is not None else None
            grown = True
        if not grown:
            break
    pics = [p for p in pics if strong(p)]
    alive = {id(p) for p in pics}
    words = [
        wd
        for wd in words
        if wd["pic"] not in alive
        and not any(p[0] <= (wd["x0"] + wd["x1"]) / 2 <= p[2] and p[1] <= (wd["y0"] + wd["y1"]) / 2 <= p[3] for p in pics)
    ]

    def in_picture(x0, y0, x1, y1) -> bool:
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        return any(p[0] - 4 <= cx <= p[2] + 4 and p[1] - 4 <= cy <= p[3] + 4 for p in pics)

    for p in pics:
        pad = 4
        x0, y0, x1, y1 = max(0, p[0] - pad), max(0, p[1] - pad), min(w, p[2] + pad), min(h, p[3] + pad)
        raw.pictures.append(PictureBox(x0 * k, y0 * k, x1 * k, y1 * k, image=Image.fromarray(clean_rgb[y0:y1, x0:x1])))

    # tables, leaders and rules that are really part of a picture
    raw.tables = [
        t
        for t in tables
        if not in_picture(t.x0 / k, t.top / k, t.x1 / k, t.bottom / k) and (t.width >= 40 or t.height >= 40)
    ]
    for (x0, x1, yb) in dot_rows:
        if not in_picture(x0, yb - 2, x1, yb + 2):
            raw.leaders.append(Leader(x0 * k, x1 * k, yb * k, "dot"))
    free_h = [l for l in free_h if not in_picture(*l)]

    # list bullets are read as "e", "o", "¢", "*"...: decide from the shape
    firsts: Dict[tuple, dict] = {}
    for wd in words:
        cur = firsts.get(wd["line"])
        if cur is None or wd["x0"] < cur["x0"]:
            firsts[wd["line"]] = wd
    for wd in firsts.values():
        if len(wd["text"]) != 1:
            continue
        bw, bh = wd["x1"] - wd["x0"], wd["y1"] - wd["y0"]
        if not (0.12 * body_em <= bh <= 0.5 * body_em and abs(bw - bh) <= 0.3 * max(bw, bh)):
            continue
        if work[wd["y0"] : wd["y1"], wd["x0"] : wd["x1"]].mean() >= 0.6:
            wd["text"] = "\u2022"
            wd["conf"] = max(wd["conf"], 90.0)
            wd["bullet"] = True

    # a lone "a" as tall as a capital letter is "à" (the accent is often lost)
    if "fra" in langs:
        for wd in words:
            if wd["text"] == "a" and (wd["y1"] - wd["y0"]) >= 0.66 * body_em and wd["em"] > 1.2 * body_em:
                wd["text"] = "\u00e0"
                wd["em"] = _word_em(wd, dpi)

    # a comma or full stop standing just before a word is easily dropped by the OCR
    anyword = np.zeros_like(ink)
    for wd in words:
        anyword[wd["y0"] : wd["y1"], wd["x0"] : wd["x1"]] = 1
    for wd in words:
        em = wd["em"]
        base = wd["y1"] if not any(c in DESCENDERS for c in wd["text"]) else wd["y1"] - 0.21 * em
        xa, xb = int(wd["x0"] - 0.55 * em), int(wd["x0"] - 0.06 * em)
        ya, yb = int(base - 0.22 * em), int(base + 0.3 * em)
        if xa < 0 or xb <= xa or ya < 0 or yb > h:
            continue
        region = work[ya:yb, xa:xb]
        if region.sum() < 4 or anyword[ya:yb, xa:xb].any() or not wd["text"][0].isalnum():
            continue
        ys, xs = np.where(region > 0)
        mw, mh = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
        if mw <= 0.26 * em and mh <= 0.45 * em and xs.min() > 0:
            below = (ya + ys.max()) - base
            wd["text"] = ("," if below >= 0.07 * em and mh > 1.15 * mw else ".") + " " + wd["text"]
            wd["x0"] = xa + int(xs.min())
    # ... or swallowed into the box of the word that follows it (", le")
    for wd in words:
        if not wd["text"][0].isalnum() or wd["x1"] - wd["x0"] < 8:
            continue
        em = max(wd["em"], 6.0)
        crop = work[wd["y0"] : wd["y1"], wd["x0"] : wd["x1"]]
        cols = np.where(crop.any(axis=0))[0]
        if len(cols) < 3:
            continue
        gaps = np.where(np.diff(cols) > 0.12 * em)[0]
        if len(gaps) == 0:
            continue
        first = cols[: gaps[0] + 1]
        mark = crop[:, first[0] : first[-1] + 1]
        rows = np.where(mark.any(axis=1))[0]
        if len(first) <= 0.26 * em and len(rows) and rows[0] >= 0.5 * crop.shape[0] and (rows[-1] - rows[0] + 1) <= 0.45 * em:
            wd["text"] = ("," if (rows[-1] - rows[0] + 1) > 1.15 * len(first) else ".") + " " + wd["text"]

    # ---- font size, baseline and stroke weight, line by line
    by_line: Dict[tuple, List[dict]] = {}
    for wd in words:
        by_line.setdefault(wd["line"], []).append(wd)
    for line_words in by_line.values():
        ems = [wd["em"] for wd in line_words if len(wd["text"]) >= 2 or len(line_words) == 1]
        if not ems:
            ems = [wd["em"] for wd in line_words]
        em = float(np.median(ems))
        bases = [wd["y1"] for wd in line_words if not any(c in DESCENDERS for c in wd["text"])]
        base = float(np.median(bases)) if bases else float(np.median([wd["y1"] for wd in line_words])) - 0.21 * em
        for wd in line_words:
            raw.words.append(
                Word(
                    text=wd["text"],
                    x0=wd["x0"] * k,
                    x1=wd["x1"] * k,
                    top=(base - 0.79 * em) * k,
                    bottom=(base + 0.21 * em) * k,
                    size=em * k,
                    conf=wd["conf"],
                    stroke=wd.get("nsw", 0.0),
                    italic=wd.get("slant", 0.0) > 1.02 and wd["conf"] >= 50,
                )
            )
    for (x0, y0, x1, y1, ticked) in tick_boxes:
        if in_picture(x0, y0, x1, y1):
            continue
        side = float(y1 - y0)
        size_px = max(body_em, side / 0.72)
        raw.words.append(
            Word(
                text="\u2612" if ticked else CHECKBOX,
                x0=x0 * k,
                x1=x1 * k,
                top=(y1 - 0.79 * size_px) * k,
                bottom=(y1 + 0.21 * size_px) * k,
                size=body_em * k,
                conf=100.0,
            )
        )

    _settle_sizes(raw.words)
    _settle_bold(raw.words)
    _settle_italic(raw.words)
    _drop_orphans(raw.words)

    # ---- loose horizontal lines: underline of the words above, or a rule to write on
    for (x0, y0, x1, y1) in free_h:
        y = (y0 + y1) / 2.0 * k
        a, b = x0 * k, x1 * k
        under = [
            wd
            for wd in raw.words
            if wd.top + 0.5 * wd.height <= y <= wd.bottom + 0.35 * wd.height and min(wd.x1, b) - max(wd.x0, a) > 0.5 * wd.width
        ]
        covered_len = sum(min(wd.x1, b) - max(wd.x0, a) for wd in under)
        if under and covered_len >= 0.5 * (b - a):
            for wd in under:
                wd.underline = True
        else:
            raw.rules.append(Rule(a, b, y, max(0.5, (y1 - y0) * k)))
    return raw


def _drop_orphans(words: List[Word]) -> None:
    """Remove lone punctuation marks far from any word (specks read as ':' or '.')."""
    keep = []
    for wd in words:
        if any(c.isalnum() for c in wd.text) or wd.text in (CHECKBOX, "☒"):
            keep.append(wd)
            continue
        neighbour = any(
            o is not wd
            and abs(o.cy - wd.cy) < 0.6 * max(o.height, wd.height)
            and min(abs(o.x0 - wd.x1), abs(wd.x0 - o.x1)) < 1.5 * max(o.size, wd.size)
            and any(c.isalnum() for c in o.text)
            and wd.size >= 0.6 * o.size
            for o in words
        )
        if neighbour:
            keep.append(wd)
    words[:] = keep


def _settle_sizes(words: List[Word]) -> None:
    """Give all text of (nearly) the same measured size one common value (0.1 pt steps).

    Rounding to real font sizes is decided later, for the document as a whole."""
    sizes = sorted(set(round(wd.size, 1) for wd in words if wd.size > 0))
    if not sizes:
        return
    clusters: List[List[float]] = [[sizes[0]]]
    for s in sizes[1:]:
        if s <= clusters[-1][0] * 1.09:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    centre = {}
    for cl in clusters:
        members = [wd.size for wd in words if cl[0] - 0.05 <= round(wd.size, 1) <= cl[-1] + 0.05]
        c = float(np.median(members)) if members else cl[0]
        c = max(4.0, round(c, 1))
        for s in cl:
            centre[s] = c
    for wd in words:
        wd.size = centre.get(round(wd.size, 1), max(4.0, round(wd.size, 1)))


def _settle_italic(words: List[Word]) -> None:
    """Short tokens (numbers, "de", "n°") cannot be judged alone: they follow their neighbours."""
    ordered = sorted(words, key=lambda wd: (round(wd.cy / 3.0), wd.x0))
    for i, cur in enumerate(ordered):
        if sum(c.isalnum() for c in cur.text) >= 3:
            continue
        prev = ordered[i - 1] if i > 0 and abs(ordered[i - 1].cy - cur.cy) < 3 else None
        nxt = ordered[i + 1] if i + 1 < len(ordered) and abs(ordered[i + 1].cy - cur.cy) < 3 else None
        near = [o for o in (prev, nxt) if o is not None and sum(c.isalnum() for c in o.text) >= 3]
        if near:
            cur.italic = all(o.italic for o in near)
        elif prev is not None:
            cur.italic = prev.italic
    # one slanted word alone in an upright line is more likely a misreading than an emphasis
    for i, cur in enumerate(ordered):
        if not cur.italic:
            continue
        prev = ordered[i - 1] if i > 0 and abs(ordered[i - 1].cy - cur.cy) < 3 else None
        nxt = ordered[i + 1] if i + 1 < len(ordered) and abs(ordered[i + 1].cy - cur.cy) < 3 else None
        if (prev is None or not prev.italic) and (nxt is None or not nxt.italic) and len(cur.text) < 6:
            cur.italic = False


def _two_groups(values: List[float]) -> Optional[float]:
    """Threshold separating light and heavy strokes, or None when the page has one weight."""
    vals = np.sort(np.asarray(values, dtype=np.float64))
    if len(vals) < 6:
        return None
    best, best_thr = 0.0, None
    for i in range(2, len(vals) - 1):
        lo, hi = vals[:i], vals[i:]
        between = len(lo) * len(hi) * (hi.mean() - lo.mean()) ** 2
        if between > best:
            best, best_thr = between, (lo, hi)
    if best_thr is None:
        return None
    lo, hi = best_thr
    if len(hi) < 2 or hi.mean() < 1.28 * lo.mean():
        return None
    # the two groups must be distinct: little overlap around the cut
    cut = (lo.max() + hi.min()) / 2.0
    spread = (hi.mean() - lo.mean())
    if (np.percentile(hi, 15) - np.percentile(lo, 85)) < 0.12 * spread:
        return None
    return float(cut)


def _settle_bold(words: List[Word]) -> None:
    """Bold = strokes clearly heavier than the rest of the page (measured on this very scan)."""
    ref = [wd for wd in words if wd.stroke > 0 and wd.conf >= 60 and sum(c.isalnum() for c in wd.text) >= 3]
    if len(ref) < 6:
        return
    body = float(np.median([wd.size for wd in ref]))
    # small print is thickened too much by the scanner to be judged
    pool = [wd.stroke for wd in ref if wd.size >= 0.7 * body]
    cut = _two_groups(pool)
    if cut is None:
        return
    for wd in words:
        if sum(c.isalnum() for c in wd.text) >= 2:
            wd.bold = wd.size >= 0.7 * body and wd.stroke > cut
    # short tokens (":", "à", "1") follow the word they are attached to
    ordered = sorted(words, key=lambda wd: (round(wd.cy / 3.0), wd.x0))
    for i, cur in enumerate(ordered):
        if sum(c.isalnum() for c in cur.text) >= 2:
            continue
        prev = ordered[i - 1] if i > 0 else None
        nxt = ordered[i + 1] if i + 1 < len(ordered) else None
        if prev is not None and abs(prev.cy - cur.cy) < 3 and cur.x0 - prev.x1 < cur.size:
            cur.bold = prev.bold and (nxt is None or abs(nxt.cy - cur.cy) >= 3 or nxt.bold or nxt.x0 - cur.x1 > cur.size)
