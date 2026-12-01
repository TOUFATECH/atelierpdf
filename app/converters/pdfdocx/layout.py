"""Rebuild paragraphs, tab stops, tables and side-by-side blocks from the raw content of a page."""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .metrics import text_width
from .model import (
    Block,
    Box,
    Break,
    Cell,
    Leader,
    PageLayout,
    PageNumber,
    Para,
    PictureBlock,
    PictureBox,
    RawPage,
    Rule,
    Run,
    TabMark,
    TableBlock,
    TableBox,
    Word,
)

BULLET_RE = re.compile(r"^(?:[•●▪■◦○‣➤✓✔☐☒*·]|[-–—]|\(?\d{1,3}[.)]|\(?[a-zA-Z][.)])$")
LINE_GAP = 0.15          # natural extra leading of a single-spaced line, as a share of the font size


# ------------------------------------------------------------------------- lines
@dataclass
class _Line:
    words: List[Word] = field(default_factory=list)
    leaders: List[Leader] = field(default_factory=list)

    @property
    def items(self) -> list:
        return sorted(self.words + self.leaders, key=lambda i: i.x0)

    @property
    def x0(self) -> float:
        return min(i.x0 for i in self.items)

    @property
    def x1(self) -> float:
        return max(i.x1 for i in self.items)

    @property
    def size(self) -> float:
        if not self.words:
            return 0.0
        sizes = sorted(w.size for w in self.words for _ in range(max(1, len(w.text))))
        return sizes[len(sizes) // 2]

    @property
    def top(self) -> float:
        if self.words:
            return min(w.top for w in self.words)
        return min(l.y for l in self.leaders) - 0.79 * self._leader_size

    @property
    def bottom(self) -> float:
        if self.words:
            return max(w.bottom for w in self.words)
        return max(l.y for l in self.leaders) + 0.21 * self._leader_size

    _leader_size: float = 11.0

    @property
    def baseline(self) -> float:
        if self.words:
            return statistics.median(w.bottom - 0.21 * w.size for w in self.words)
        return self.leaders[0].y

    @property
    def all_bold(self) -> bool:
        ws = [w for w in self.words if any(c.isalnum() for c in w.text)]
        return bool(ws) and all(w.bold for w in ws)

    @property
    def form(self) -> bool:
        """A line made to be filled in or aligned on tab stops (not flowing text)."""
        return bool(self.leaders) or getattr(self, "_tabs", False)


def _group_lines(words: Sequence[Word], leaders: Sequence[Leader], body_size: float) -> List[_Line]:
    lines: List[_Line] = []
    for w in sorted(words, key=lambda w: (w.cy, w.x0)):
        target = None
        for ln in reversed(lines[-8:]):
            top, bottom = min(x.top for x in ln.words), max(x.bottom for x in ln.words)
            ov = min(bottom, w.bottom) - max(top, w.top)
            if ov > 0.5 * min(bottom - top, w.height):
                target = ln
                break
        if target is None:
            target = _Line()
            lines.append(target)
        target.words.append(w)
    for ln in lines:
        ln.words.sort(key=lambda w: w.x0)

    loose: List[Leader] = []
    for ld in leaders:
        host = None
        for ln in lines:
            if ln.top + 0.35 * (ln.bottom - ln.top) <= ld.y <= ln.bottom + 0.12 * (ln.bottom - ln.top):
                host = ln
                break
        if host is not None:
            host.leaders.append(ld)
        else:
            loose.append(ld)
    # leaders alone on their row ("......................") form their own lines
    loose.sort(key=lambda l: (l.y, l.x0))
    for ld in loose:
        if lines and not lines[-1].words and abs(lines[-1].leaders[0].y - ld.y) < 2.5:
            lines[-1].leaders.append(ld)
        else:
            ln = _Line(leaders=[ld])
            ln._leader_size = body_size
            lines.append(ln)
    lines.sort(key=lambda l: (l.baseline, l.x0))
    return lines


def _line_inlines(ln: _Line, left: float, right: float, body_size: float, loose_tol: float):
    """Turn a line into runs and tab marks. Returns (inlines, start_x, has_tabs)."""
    items = ln.items
    size = ln.size or body_size
    gaps = []
    for a, b in zip(ln.words, ln.words[1:]):
        if not b.glued:
            gaps.append(b.x0 - a.x1)
    # the usual word space on this line (lower quartile: a few very wide gaps must not count)
    base_gap = sorted(gaps)[len(gaps) // 4] if gaps else 0.3 * size
    tab_gap = min(max(1.2 * size, 3.2 * base_gap), 4.0 * size)

    inlines: list = []
    has_tabs = False
    prev = None
    for idx, it in enumerate(items):
        nxt = items[idx + 1] if idx + 1 < len(items) else None
        if isinstance(it, Leader):
            has_tabs = True
            if isinstance(nxt, Word):
                inlines.append(TabMark(pos=it.x1 - left, align="left", leader=it.style, size=size))
                if nxt.x0 - it.x1 > 0.2 * size:
                    inlines.append(TabMark(pos=nxt.x0 - left, align="left", leader="none", size=size))
            else:
                flush = right - it.x1 <= max(4.0, loose_tol * 2)
                inlines.append(
                    TabMark(pos=(right if flush else it.x1) - left, align="right" if flush else "left", leader=it.style, size=size)
                )
            prev = it
            continue
        w: Word = it
        if isinstance(prev, Word):
            gap = w.x0 - prev.x1
            if w.glued:
                pass
            elif gap > tab_gap:
                has_tabs = True
                inlines.append(TabMark(pos=w.x0 - left, align="left", leader="none", size=size))
            else:
                _append_text(inlines, " ", prev)
        elif isinstance(prev, Leader):
            pass  # the tab created by the leader already brings us to this word
        _append_text(inlines, w.text, w)
        prev = w
    return inlines, items[0].x0, has_tabs


def _same_format(r: Run, w: Word, size: float) -> bool:
    return (
        r.bold == w.bold
        and r.italic == w.italic
        and r.underline == w.underline
        and abs(r.size - size) < 0.26
        and r.family == w.family
    )


def _append_text(inlines: list, text: str, w: Word) -> None:
    """Add a word (or the space that follows `w` when text == " ")."""
    size = w.size or 11.0
    last = inlines[-1] if inlines else None
    if text == " ":
        if isinstance(last, Run):
            last.text += " "
        return
    if isinstance(last, Run):
        # the space just added belongs to the plain side when underlining starts or stops
        if last.text.endswith(" ") and last.underline and not w.underline:
            last.text = last.text[:-1]
            inlines.append(Run(text=" " + text, bold=w.bold, italic=w.italic, underline=False, size=size, family=w.family))
            return
        if _same_format(last, w, size):
            last.text += text
            return
    inlines.append(Run(text=text, bold=w.bold, italic=w.italic, underline=w.underline, size=size, family=w.family))


# -------------------------------------------------------------------- paragraphs
def _build_paragraphs(
    words: Sequence[Word],
    leaders: Sequence[Leader],
    left: float,
    right: float,
    body_size: float,
    scanned: bool,
) -> List[Para]:
    lines = _group_lines(words, leaders, body_size)
    if not lines:
        return []
    width = max(1.0, right - left)
    tol = (3.0 if scanned else 1.5) + 0.004 * width
    centre = (left + right) / 2.0

    prepared = []
    for ln in lines:
        inl, start, tabs = _line_inlines(ln, left, right, body_size, tol)
        ln._tabs = tabs
        prepared.append((ln, inl))

    def is_centred(ln: _Line) -> bool:
        return (
            abs((ln.x0 + ln.x1) / 2.0 - centre) <= max(tol * 1.5, 0.012 * width)
            and ln.x0 - left > 0.06 * width
            and right - ln.x1 > 0.06 * width
        )

    groups: List[List[int]] = []
    for i, (ln, _) in enumerate(prepared):
        if not groups:
            groups.append([i])
            continue
        g = groups[-1]
        a = prepared[g[-1]][0]
        size = ln.size or body_size
        pitch = ln.baseline - a.baseline
        join = True
        if a.form or ln.form or not a.words or not ln.words:
            join = False
        elif abs((a.size or body_size) - size) > max(0.6, 0.07 * size):
            join = False
        elif a.all_bold != ln.all_bold:
            join = False
        elif pitch > 1.85 * size or pitch < 0.7 * size:
            join = False
        elif BULLET_RE.match(ln.words[0].text):
            join = False
        else:
            if len(g) >= 2:
                prev_pitch = a.baseline - prepared[g[-2]][0].baseline
                if abs(pitch - prev_pitch) > 0.22 * size:
                    join = False
            if join:
                both_centred = is_centred(a) and is_centred(ln)
                if not both_centred:
                    # would the first word of this line have fitted at the end of the previous one?
                    first = ln.words[0]
                    room_edge = max(max(prepared[j][0].x1 for j in g), right if len(g) == 1 else 0)
                    fits = a.x1 + 0.28 * size + first.width <= room_edge - tol
                    ref_x0 = prepared[g[1]][0].x0 if len(g) >= 2 else a.x0
                    if fits:
                        join = False
                    elif len(g) >= 2 and abs(ln.x0 - ref_x0) > 0.8 * size:
                        join = False
                    elif len(g) == 1 and ln.x0 - a.x0 > 0.8 * size and not BULLET_RE.match(a.words[0].text):
                        join = False
                    elif len(g) == 1 and a.x0 - ln.x0 > 4.0 * size:
                        join = False
        if join:
            g.append(i)
        else:
            groups.append([i])

    paras: List[Para] = []
    for g in groups:
        g_lines = [prepared[i][0] for i in g]
        size = statistics.median([l.size or body_size for l in g_lines])
        p = Para(size=size)
        p.x0 = min(l.x0 for l in g_lines)
        p.x1 = max(l.x1 for l in g_lines)
        p.top = g_lines[0].baseline - 0.79 * (g_lines[0].size or body_size)
        p.bottom = g_lines[-1].baseline + 0.21 * (g_lines[-1].size or body_size)
        n = len(g_lines)

        # ---- alignment
        first = g_lines[0]
        if n == 1:
            if first.form:
                p.align = "left"
            elif is_centred(first):
                p.align = "center"
            elif right - first.x1 <= tol and first.x0 - left > 0.3 * width:
                p.align = "right"
            else:
                p.align = "left"
        else:
            body = g_lines[:-1]
            xs0 = [l.x0 for l in g_lines[1:]] or [first.x0]
            left_ok = max(xs0) - min(xs0) <= 2 * tol
            right_ok = max(l.x1 for l in body) - min(l.x1 for l in body) <= 2 * tol and (n > 2 or right - body[0].x1 <= 3 * tol)
            centres = [(l.x0 + l.x1) / 2.0 for l in g_lines]
            if all(is_centred(l) for l in g_lines):
                p.align = "center"
            elif left_ok and right_ok:
                p.align = "justify"
            elif not left_ok and max(l.x1 for l in g_lines) - min(l.x1 for l in g_lines) <= 2 * tol:
                p.align = "right"
            elif max(centres) - min(centres) <= 2 * tol and not left_ok:
                p.align = "center"
            else:
                p.align = "left"

        # ---- indents
        if p.align in ("left", "justify"):
            rest_x0 = min(l.x0 for l in g_lines[1:]) if n > 1 else first.x0
            p.indent_left = max(0.0, rest_x0 - left)
            if p.indent_left < tol:
                p.indent_left = 0.0
            fl = first.x0 - rest_x0
            p.first_line = fl if abs(fl) > max(tol, 0.5 * size) else 0.0
            if p.first_line == 0.0 and n > 1:
                p.indent_left = max(0.0, min(first.x0, rest_x0) - left)
                if p.indent_left < tol:
                    p.indent_left = 0.0
            if p.align == "justify":
                ir = right - max(l.x1 for l in g_lines)
                p.indent_right = ir if ir > (tol if scanned else 1.0) else 0.0
        elif p.align == "right":
            ir = right - max(l.x1 for l in g_lines)
            p.indent_right = ir if ir > tol else 0.0

        # ---- line pitch
        if n > 1:
            pitches = [b.baseline - a.baseline for a, b in zip(g_lines, g_lines[1:])]
            pitch = statistics.median(pitches)
            if abs(pitch - 1.15 * size) > 0.05 * size:
                p.line_pitch = round(pitch * 4) / 4.0

        # ---- text
        centred_block = p.align == "center" and n > 1
        for k, i in enumerate(g):
            ln, inl = prepared[i]
            if k > 0:
                if centred_block:
                    p.inlines.append(Break())
                else:
                    last = p.inlines[-1] if p.inlines else None
                    if isinstance(last, Run) and not last.text.endswith("-"):
                        last.text += " "
                    elif not isinstance(last, Run):
                        pass
            for item in inl:
                if isinstance(item, TabMark):
                    item.pos -= p.indent_left if False else 0.0
                    p.inlines.append(item)
                else:
                    last = p.inlines[-1] if p.inlines else None
                    if (
                        isinstance(last, Run)
                        and last.bold == item.bold
                        and last.italic == item.italic
                        and last.underline == item.underline
                        and abs(last.size - item.size) < 0.26
                        and last.family == item.family
                    ):
                        last.text += item.text
                    else:
                        p.inlines.append(item)
        # a line that starts with a leader keeps its left position through the indent
        if g_lines[0].form and not p.indent_left:
            p.indent_left = max(0.0, g_lines[0].x0 - left)
            if p.indent_left < tol:
                p.indent_left = 0.0
        # wider than the text block (a page-foot address line, say): hang into the margins
        if p.x0 < left - 2 * tol:
            p.indent_left = p.x0 - left - 2.0
            p.first_line = 0.0
        if p.x1 > right + 2 * tol:
            p.indent_right = right - p.x1 - 6.0
        paras.append(p)
    return paras


# ------------------------------------------------------ tabs -> real characters
NBSP = "\u00a0"


def _resolve_tabs(p: Para, left: float, right: float) -> None:
    """Replace tab marks with literal dots / underscores / spaces.

    Many viewers (phone previews above all) ignore custom tab stops and their dotted leaders,
    so a form rebuilt with tabs would show there as bare labels. Real characters render
    everywhere; they are counted with the font's own metrics so each run ends where it should."""
    if not any(isinstance(i, TabMark) for i in p.inlines):
        return
    x = left + p.indent_left + max(0.0, p.first_line)
    out: list = []
    for it in p.inlines:
        if isinstance(it, Run):
            x += text_width(it.text, it.size, it.family, it.bold, it.italic)
            out.append(it)
            continue
        if isinstance(it, (Break, PageNumber)):
            if isinstance(it, PageNumber):
                x += text_width("8", it.size, it.family)
            out.append(it)
            continue
        target = min(left + it.pos, right)
        size = it.size or p.size
        family = next((r.family for r in p.inlines if isinstance(r, Run)), "sans")
        if it.leader == "dot":
            ch, room = ".", target - x - (0.12 * size if it.align == "right" else 0.0)
        elif it.leader == "line":
            ch, room = "_", target - x
        else:
            ch, room = NBSP, target - x
        unit = text_width(ch, size, family)
        n = int(room // unit) if ch != NBSP else int(round(room / unit))
        if ch != NBSP and x + n * unit > right - 0.02 * size:
            n -= 1
        if ch == NBSP and n < 1:
            n = 1
        elif ch != NBSP and n < 3:
            continue  # no room for a visible row of dots
        prev = out[-1] if out else None
        if ch != NBSP and isinstance(prev, Run) and prev.text and not prev.text.endswith((" ", NBSP)):
            prev.text += " "
            x += text_width(" ", prev.size, prev.family, prev.bold, prev.italic)
            n = max(3, int((target - x - (0.12 * size if it.align == "right" else 0.0)) // unit))
        out.append(Run(text=ch * n, size=size, family=family))
        x += n * unit
    p.inlines = out


def _resolve_blocks(blocks: Sequence[Block], left: float, right: float) -> None:
    for b in blocks:
        if isinstance(b, Para):
            _resolve_tabs(b, left, right)
        elif isinstance(b, TableBlock):
            for cell in b.cells:
                _resolve_blocks(cell.blocks, b.xs[cell.c0], b.xs[min(cell.c1, len(b.xs) - 2) + 1])


# ------------------------------------------------------------------------ tables
def _cluster(values: Sequence[float], tol: float) -> List[float]:
    out: List[List[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def _build_table(t: TableBox, words, leaders, body_size: float, scanned: bool) -> TableBlock:
    tol = 4.0 if scanned else 2.5
    xs = _cluster([c.x0 for c in t.cells] + [c.x1 for c in t.cells], tol)
    ys = _cluster([c.top for c in t.cells] + [c.bottom for c in t.cells], tol)
    if len(xs) < 2:
        xs = [t.x0, t.x1]
    if len(ys) < 2:
        ys = [t.top, t.bottom]

    def nearest(vals: List[float], v: float) -> int:
        return min(range(len(vals)), key=lambda i: abs(vals[i] - v))

    tb = TableBlock(xs=xs, ys=ys, border=t.border, top=ys[0], bottom=ys[-1], x0=xs[0], x1=xs[-1])
    taken = set()
    for c in sorted(t.cells, key=lambda c: (c.top, c.x0)):
        c0, c1 = nearest(xs, c.x0), nearest(xs, c.x1) - 1
        r0, r1 = nearest(ys, c.top), nearest(ys, c.bottom) - 1
        if c1 < c0 or r1 < r0:
            continue
        span = {(r, cc) for r in range(r0, r1 + 1) for cc in range(c0, c1 + 1)}
        if span & taken:
            continue
        taken |= span
        cw = [w for w in words if c.x0 - 1 <= (w.x0 + w.x1) / 2.0 <= c.x1 + 1 and c.top - 1 <= w.cy <= c.bottom + 1]
        cl = [l for l in leaders if c.x0 - 1 <= (l.x0 + l.x1) / 2.0 <= c.x1 + 1 and c.top - 1 <= l.y <= c.bottom + 1]
        cell = Cell(r0=r0, c0=c0, r1=r1, c1=c1)
        paras = _build_paragraphs(cw, cl, xs[c0], xs[c1 + 1], body_size, scanned)
        _space_blocks(paras, ys[r0] + 1.0)
        if paras:
            ctop, cbot = paras[0].top, paras[-1].bottom
            free_top, free_bot = ctop - ys[r0], ys[r1 + 1] - cbot
            line_h = 1.15 * paras[0].size
            if free_top > 0.6 * line_h and abs(free_top - free_bot) <= max(0.35 * line_h, 0.12 * (ys[r1 + 1] - ys[r0])):
                cell.valign = "center"
                paras[0].space_before = 0.0
            elif free_top > 1.5 * line_h and free_bot < 0.5 * line_h:
                cell.valign = "bottom"
                paras[0].space_before = 0.0
        cell.blocks = list(paras)
        tb.cells.append(cell)
    # grid positions never covered by a detected cell (broken borders): fill with empty cells
    for r in range(len(ys) - 1):
        for cc in range(len(xs) - 1):
            if (r, cc) not in taken:
                tb.cells.append(Cell(r0=r, c0=cc, r1=r, c1=cc))
    tb.row_min_heights = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    return tb


# --------------------------------------------------------------------- page level
def _space_blocks(blocks: List[Block], start_y: float) -> None:
    """Set the space before each block from the vertical gaps measured on the page."""
    prev_bottom = start_y
    prev_size = 0.0
    for b in blocks:
        size = getattr(b, "size", 0.0) or prev_size
        natural = LINE_GAP * size if isinstance(b, Para) else 0.0
        gap = b.top - prev_bottom - natural
        b.space_before = max(0.0, round(gap * 2) / 2.0)
        prev_bottom = b.bottom
        prev_size = size


def _picture_block(pic: PictureBox, left: float, right: float) -> PictureBlock:
    pb = PictureBlock(image=pic.image, width=pic.width, height=pic.height, x0=pic.x0, x1=pic.x1, top=pic.top, bottom=pic.bottom)
    width = max(1.0, right - left)
    centre = (pic.x0 + pic.x1) / 2.0
    if abs(centre - (left + right) / 2.0) <= 0.02 * width and pic.x0 - left > 0.05 * width:
        pb.align = "center"
    elif right - pic.x1 <= 0.02 * width and pic.x0 - left > 0.3 * width:
        pb.align = "right"
    else:
        pb.align = "left"
        pb.indent_left = pic.x0 - left if (pic.x0 >= left or pic.x0 < left - 3) else 0.0
    return pb


FOOT_ZONE = 0.855        # blocks starting below this share of the page height are the page foot


def content_bounds(raw: RawPage, body_only: bool = False, text_only: bool = False) -> Optional[Tuple[float, float, float, float]]:
    """Bounding box of what is printed on the page. With body_only, the page foot is left out
    (an address line running wider than the text must not widen the text block). With
    text_only, only running text counts: frames and tables usually overhang it a little."""
    limit = FOOT_ZONE * raw.height if body_only else float("inf")
    xs0, xs1, ys0, ys1 = [], [], [], []
    if text_only:
        free = [
            w
            for w in raw.words
            if w.top < limit
            and not any(t.contains((w.x0 + w.x1) / 2.0, w.cy, pad=1.0) for t in raw.tables)
            and not any(p.contains((w.x0 + w.x1) / 2.0, w.cy) for p in raw.pictures if not p.background)
        ]
        if len(free) >= 12:
            lead = [l for l in raw.leaders if l.y < limit]
            return (
                min([w.x0 for w in free] + [l.x0 for l in lead]),
                max([w.x1 for w in free] + [l.x1 for l in lead]),
                min(w.top for w in free),
                max(w.bottom for w in free),
            )
        return content_bounds(raw, body_only=body_only)
    for w in raw.words:
        if w.top < limit:
            xs0.append(w.x0), xs1.append(w.x1), ys0.append(w.top), ys1.append(w.bottom)
    for l in raw.leaders:
        if l.y < limit:
            xs0.append(l.x0), xs1.append(l.x1)
    for t in raw.tables:
        if t.top < limit:
            xs0.append(t.x0), xs1.append(t.x1), ys0.append(t.top), ys1.append(t.bottom)
    for p in raw.pictures:
        if not p.background and p.top < limit:
            xs0.append(p.x0), xs1.append(p.x1), ys0.append(p.top), ys1.append(p.bottom)
    if not xs0 or not ys0:
        return content_bounds(raw) if body_only else None
    return min(xs0), max(xs1), min(ys0), max(ys1)


def body_font(raw_pages: Sequence[RawPage]) -> Tuple[float, str]:
    sizes, fams = [], []
    for raw in raw_pages:
        for w in raw.words:
            n = max(1, len(w.text))
            sizes.extend([w.size] * n)
            fams.extend([w.family] * n)
    if not sizes:
        return 11.0, "sans"
    sizes.sort()
    size = sizes[len(sizes) // 2]
    fam = max(set(fams), key=fams.count)
    return size, fam


def build_page(raw: RawPage, left: float, right: float, body_size: float) -> PageLayout:
    page = PageLayout(width=raw.width, height=raw.height, left=left, right=right, body_size=body_size, scanned=raw.scanned)
    scanned = raw.scanned

    # rules that carry no text become lines to write on
    leaders = list(raw.leaders) + [Leader(r.x0, r.x1, r.y, "line") for r in raw.rules if r.x1 - r.x0 >= 12]

    pictures = [p for p in raw.pictures if not p.background and p.image is not None]

    def in_table(x: float, y: float) -> bool:
        return any(t.contains(x, y, pad=1.0) for t in raw.tables)

    def in_picture(x: float, y: float) -> bool:
        return any(p.contains(x, y) for p in pictures)

    free_words = [w for w in raw.words if not in_table((w.x0 + w.x1) / 2.0, w.cy) and not in_picture((w.x0 + w.x1) / 2.0, w.cy)]
    free_leaders = [l for l in leaders if not in_table((l.x0 + l.x1) / 2.0, l.y) and not in_picture((l.x0 + l.x1) / 2.0, l.y)]

    blocks: List[Block] = []
    blocks.extend(_build_paragraphs(free_words, free_leaders, left, right, body_size, scanned))
    for t in raw.tables:
        if any(p.contains((t.x0 + t.x1) / 2.0, (t.top + t.bottom) / 2.0) for p in pictures):
            continue
        blocks.append(_build_table(t, raw.words, leaders, body_size, scanned))
    pic_blocks = [_picture_block(p, left, right) for p in pictures]

    # ---- blocks standing next to a picture go into one invisible row with it
    for pb in pic_blocks:
        side = [
            b
            for b in blocks
            if isinstance(b, Para)
            and pb.top - 2 <= (b.top + b.bottom) / 2.0 <= pb.bottom + 2
            and (b.x0 >= pb.x1 - 2 or b.x1 <= pb.x0 + 2)
        ]
        if not side:
            blocks.append(pb)
            continue
        for b in side:
            blocks.remove(b)
        right_side = [b for b in side if b.x0 >= pb.x1 - 2]
        left_side = [b for b in side if b.x1 <= pb.x0 + 2]
        xs = [left]
        cells: List[Tuple[float, float, List[Block]]] = []
        if left_side:
            edge = (max(b.x1 for b in left_side) + pb.x0) / 2.0
            cells.append((left, edge, left_side))
            cells.append((edge, pb.x1 + 3 if right_side else right, [pb]))
        else:
            cells.append((min(left, pb.x0) if pb.x0 - left < 30 else pb.x0, pb.x1 + 3 if right_side else right, [pb]))
        if right_side:
            cells.append((cells[-1][1], right, right_side))
        tb = TableBlock(xs=[cells[0][0]] + [c[1] for c in cells], ys=[pb.top, max(pb.bottom, max(b.bottom for b in side))], border=0.0)
        tb.x0, tb.x1, tb.top, tb.bottom = tb.xs[0], tb.xs[-1], tb.ys[0], tb.ys[1]
        for ci, (cx0, cx1, content) in enumerate(cells):
            cell = Cell(r0=0, c0=ci, r1=0, c1=ci)
            if content and isinstance(content[0], PictureBlock):
                pic = content[0]
                pic.align = "left"
                pic.indent_left = max(0.0, pic.x0 - cx0)
                pic.space_before = 0.0
                cell.blocks = [pic]
            else:
                paras = sorted(content, key=lambda b: b.top)
                # re-anchor paragraphs on the cell instead of the page
                for b in paras:
                    _reanchor(b, left, right, cx0, cx1, scanned)
                ctop, cbot = paras[0].top, paras[-1].bottom
                if tb.bottom - cbot <= 0.25 * (tb.bottom - tb.top) and ctop - tb.top > 0.3 * (tb.bottom - tb.top):
                    cell.valign = "bottom"
                    _space_blocks(paras, paras[0].top)
                elif abs((ctop + cbot) / 2.0 - (tb.top + tb.bottom) / 2.0) <= 0.15 * (tb.bottom - tb.top):
                    cell.valign = "center"
                    _space_blocks(paras, paras[0].top)
                else:
                    _space_blocks(paras, tb.top)
                cell.blocks = list(paras)
            tb.cells.append(cell)
        tb.row_min_heights = [0.0]
        blocks.append(tb)

    blocks.sort(key=lambda b: (b.top, b.x0))
    page.blocks = blocks
    return page


def _reanchor(p: Para, old_left: float, old_right: float, new_left: float, new_right: float, scanned: bool) -> None:
    """Move a paragraph from page coordinates into a narrower container (a layout cell)."""
    tol = 4.0 if scanned else 2.0
    shift = new_left - old_left
    for it in p.inlines:
        if isinstance(it, TabMark):
            it.pos = max(1.0, it.pos - shift)
    width = max(1.0, new_right - new_left)
    if abs((p.x0 + p.x1) / 2.0 - (new_left + new_right) / 2.0) <= 0.03 * width and p.x0 - new_left > 0.08 * width:
        p.align, p.indent_left, p.indent_right = "center", 0.0, 0.0
    elif new_right - p.x1 <= tol * 2 and p.x0 - new_left > 0.25 * width:
        p.align, p.indent_left, p.indent_right = "right", 0.0, max(0.0, new_right - p.x1 if new_right - p.x1 > tol else 0.0)
    else:
        p.indent_left = max(0.0, p.x0 - new_left)
        if p.indent_left < tol:
            p.indent_left = 0.0
        if p.align == "justify":
            p.indent_right = max(0.0, new_right - p.x1)
            if p.indent_right < 3 * tol:
                p.indent_right = 0.0


# ---------------------------------------------------------------- document level
def _number_fields(first: Sequence[Block], second: Optional[Sequence[Block]], page_count: int) -> None:
    """Turn the page number printed in the page foot into a live field.

    With two pages to compare, the number that goes up by one is the page number. With a
    single page, only an explicit "Page 1" (optionally "/ 1") is trusted."""
    paras1 = [b for b in first if isinstance(b, Para)]
    paras2 = [b for b in second if isinstance(b, Para)] if second is not None else None
    for i, p in enumerate(paras1):
        text = "".join(r.text for r in p.inlines if isinstance(r, Run))
        marks = []  # (start, end, total?)
        if paras2 is not None:
            if i >= len(paras2):
                continue
            other = "".join(r.text for r in paras2[i].inlines if isinstance(r, Run))
            n1, n2 = list(re.finditer(r"\d+", text)), list(re.finditer(r"\d+", other))
            if len(n1) != len(n2) or re.sub(r"\d+", "#", text) != re.sub(r"\d+", "#", other):
                continue
            for a, b in zip(n1, n2):
                va, vb = int(a.group()), int(b.group())
                if vb == va + 1 and va <= 9999:
                    marks.append((a.start(), a.end(), False))
                elif va == vb == page_count and marks:
                    marks.append((a.start(), a.end(), True))
        else:
            m = re.search(r"(?i)\bpage\s*(1)\b(?:\s*(?:/|sur|de|of)\s*(1)\b)?", text)
            if m:
                marks.append((m.start(1), m.end(1), False))
                if m.group(2):
                    marks.append((m.start(2), m.end(2), True))
            elif re.fullmatch(r"\s*-?\s*1\s*-?\s*", text):
                k = text.index("1")
                marks.append((k, k + 1, False))
        if not marks:
            continue
        out: list = []
        pos = 0
        for it in p.inlines:
            if not isinstance(it, Run):
                out.append(it)
                continue
            start, end = pos, pos + len(it.text)
            cut = start
            for (a, b, total) in marks:
                if a >= start and b <= end:
                    if a > cut:
                        out.append(Run(it.text[cut - start : a - start], it.bold, it.italic, it.underline, it.size, it.family))
                    out.append(PageNumber(total=total, bold=it.bold, italic=it.italic, size=it.size, family=it.family))
                    cut = b
            if cut < end:
                out.append(Run(it.text[cut - start :], it.bold, it.italic, it.underline, it.size, it.family))
            pos = end
        p.inlines = out


def _footer_text(blocks: Sequence[Block]) -> str:
    text = " ".join(b.text for b in blocks if isinstance(b, Para))
    return re.sub(r"\d+", "#", text).strip().lower()


def _scale_raw(raw: RawPage, k: float) -> None:
    """Scale everything on the page about its centre."""
    cx, cy = raw.width / 2.0, raw.height / 2.0
    fx = lambda x: cx + (x - cx) * k
    fy = lambda y: cy + (y - cy) * k
    for w in raw.words:
        w.x0, w.x1, w.top, w.bottom, w.size = fx(w.x0), fx(w.x1), fy(w.top), fy(w.bottom), w.size * k
    for l in raw.leaders:
        l.x0, l.x1, l.y = fx(l.x0), fx(l.x1), fy(l.y)
    for r in raw.rules:
        r.x0, r.x1, r.y = fx(r.x0), fx(r.x1), fy(r.y)
    for t in raw.tables:
        t.x0, t.x1, t.top, t.bottom = fx(t.x0), fx(t.x1), fy(t.top), fy(t.bottom)
        for c in t.cells:
            c.x0, c.x1, c.top, c.bottom = fx(c.x0), fx(c.x1), fy(c.top), fy(c.bottom)
    for p in raw.pictures:
        p.x0, p.x1, p.top, p.bottom = fx(p.x0), fx(p.x1), fy(p.top), fy(p.bottom)


def _fit_family(raw_pages: Sequence[RawPage]) -> None:
    """Scans: choose Arial or Times New Roman (and trim the size) from the measured line widths.

    A line can be stretched by justification but never be narrower than its natural width.
    If the lines are clearly narrower than Arial would set them, the text is in a serif face."""
    scanned = [r for r in raw_pages if r.scanned and r.words]
    if not scanned:
        return
    fits = {"sans": [], "serif": []}
    for raw in scanned:
        free = [
            w
            for w in raw.words
            if not any(t.contains((w.x0 + w.x1) / 2.0, w.cy, pad=1.0) for t in raw.tables)
        ]
        for ln in _group_lines(free, [], 11.0):
            ws = ln.words
            if len(ws) < 5 or sum(len(w.text) for w in ws) < 25:
                continue
            size = ln.size
            if size <= 0:
                continue
            gaps = [b.x0 - a.x1 for a, b in zip(ws, ws[1:])]
            if max(gaps) > 1.5 * size:
                continue
            for fam in ("sans", "serif"):
                natural = sum(text_width(w.text, size, fam, w.bold) for w in ws) + (len(ws) - 1) * text_width(" ", size, fam)
                fits[fam].append((ln.x1 - ln.x0) / max(1.0, natural))
    if len(fits["sans"]) < 4:
        return

    def low(values):
        v = sorted(values)
        return v[len(v) // 5]

    family = "sans" if low(fits["sans"]) >= 0.965 else "serif"
    fit = low(fits[family])
    shrink = min(1.0, max(0.88, fit / 0.985)) if fit < 0.965 else 1.0
    for raw in scanned:
        for w in raw.words:
            w.family = family
            w.size *= shrink


def _whole_point_sizes(raw_pages: Sequence[RawPage]) -> None:
    """Scanned text gets whole-point font sizes.

    Sizes read off a scan are estimates, and several viewers drop half points anyway (11.5 pt is
    shown as 11 pt, which re-wraps every paragraph). A scan is often a print at "fit to page"
    (about 96 %): when the body text measures e.g. 11.5 pt, the whole page is brought back to
    the scale where it is 12 pt, so text, margins and pictures keep their proportions."""
    scanned = [r for r in raw_pages if r.scanned and r.words]
    if not scanned:
        return
    body, _ = body_font(scanned)
    if body <= 0:
        return
    target = float(int(body + 0.5))
    k = target / body
    if abs(k - 1.0) > 0.055 or target < 6:
        k = 1.0
    if k != 1.0:
        for raw in scanned:
            b = content_bounds(raw)
            if not b:
                continue
            cx, cy = raw.width / 2.0, raw.height / 2.0
            x0, x1 = cx + (b[0] - cx) * k, cx + (b[1] - cx) * k
            y0, y1 = cy + (b[2] - cy) * k, cy + (b[3] - cy) * k
            if x0 < 17 or x1 > raw.width - 17 or y0 < 11 or y1 > raw.height - 11:
                k = min(k, 1.0)
        for raw in scanned:
            if k != 1.0:
                _scale_raw(raw, k)
    for raw in scanned:
        for w in raw.words:
            w.size = max(5.0, float(int(w.size + 0.5 - 1e-6)) if k != 1.0 else float(int(w.size + 0.25)))


def build_document(raw_pages: Sequence[RawPage]) -> List[PageLayout]:
    """Lay out every page with shared margins, and move a repeated page foot into the footer."""
    _fit_family(raw_pages)
    _whole_point_sizes(raw_pages)
    body_size, family = body_font(raw_pages)
    bounds = [content_bounds(r, body_only=True, text_only=True) for r in raw_pages]
    known = [b for b in bounds if b]
    if known:
        width = statistics.median(r.width for r in raw_pages)
        left = max(14.0, min(b[0] for b in known))
        right = min(width - 14.0, max(b[1] for b in known))
        if right - left < 100:
            left, right = 56.7, width - 56.7
    else:
        left, right = 56.7, (raw_pages[0].width if raw_pages else 595.3) - 56.7

    pages: List[PageLayout] = []
    for raw, b in zip(raw_pages, bounds):
        pl, pr = left, right
        if abs(raw.width - statistics.median(r.width for r in raw_pages)) > 2 and b:
            pl, pr = max(14.0, b[0]), min(raw.width - 14.0, b[1])
        page = build_page(raw, pl, pr, body_size)
        page.family = family
        pages.append(page)

    # ---- page foot: blocks sitting in the last 14.5 % of the page
    feet = []
    for page in pages:
        limit = FOOT_ZONE * page.height
        foot = [b for b in page.blocks if b.top >= limit]
        feet.append(foot)
    use_footer = False
    if len(pages) == 1:
        use_footer = bool(feet[0]) and len(feet[0]) < len(pages[0].blocks)
    elif feet and feet[0]:
        ref = _footer_text(feet[0])
        same = sum(1 for f in feet if f and _footer_text(f) == ref)
        use_footer = same >= max(2, int(0.6 * len(pages)))
    if use_footer:
        ref = _footer_text(feet[0])
        for page, foot in zip(pages, feet):
            if not foot or (len(pages) > 1 and _footer_text(foot) != ref):
                continue
            page.blocks = [b for b in page.blocks if b not in foot]
            if page is pages[0]:
                page.footer = foot
                second = next((f for pg, f in zip(pages[1:], feet[1:]) if f), None) if len(pages) > 1 else None
                _number_fields(foot, second, len(pages))
                _space_blocks(page.footer, foot[0].top)

    # ---- vertical frame and spacing
    tops = [min((b.top for b in p.blocks), default=None) for p in pages]
    tops = [t for t in tops if t is not None]
    top_margin = max(14.0, min(tops)) if tops else 56.7
    top_margin = min(top_margin, 110.0)
    for page in pages:
        page.top = top_margin
        _space_blocks(page.blocks, top_margin)
        body_bottom = max((b.bottom for b in page.blocks), default=page.height - 56.7)
        page.bottom = body_bottom
        _resolve_blocks(page.blocks, page.left, page.right)
        _resolve_blocks(page.footer, page.left, page.right)
    return pages
