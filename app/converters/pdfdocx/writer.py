"""Write the rebuilt pages as a Word document (python-docx)."""
from __future__ import annotations

import functools
import io
from typing import List, Optional, Sequence

from PIL import Image

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Pt

from .model import Block, Break, PageLayout, PageNumber, Para, PictureBlock, Run, TabMark, TableBlock

FONTS = {"sans": "Arial", "serif": "Times New Roman", "mono": "Courier New"}
ALIGN = {
    "left": WD_ALIGN_PARAGRAPH.LEFT,
    "center": WD_ALIGN_PARAGRAPH.CENTER,
    "right": WD_ALIGN_PARAGRAPH.RIGHT,
    "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
}
LEADER = {"none": WD_TAB_LEADER.SPACES, "dot": WD_TAB_LEADER.DOTS, "line": WD_TAB_LEADER.LINES}


def _pt(v: float) -> Pt:
    return Pt(round(float(v) * 4) / 4.0)


def _add_picture(run, stream, width_pt: float, height_pt: float) -> None:
    """Inline picture with explicit zero wrap distances.

    When those attributes are missing, some renderers (LibreOffice among them) assume 1/8 inch
    on each side: the picture is then pushed 3 mm to the right and clipped by its table cell."""
    run.add_picture(stream, width=Emu(int(width_pt * 12700)), height=Emu(max(9525, int(height_pt * 12700))))
    for inline in run._r.iter(qn("wp:inline")):
        for attr in ("distT", "distB", "distL", "distR"):
            inline.set(attr, "0")


@functools.lru_cache(maxsize=1)
def _spacer_png() -> bytes:
    """A fully transparent strip, one pixel high (see DocxWriter._spacer)."""
    buf = io.BytesIO()
    Image.new("RGBA", (16, 1), (255, 255, 255, 0)).save(buf, "PNG")
    return buf.getvalue()


def _set_fonts(rpr, name: str) -> None:
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.insert(0, fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(attr), name)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        if fonts.get(qn(attr)) is not None:
            del fonts.attrib[qn(attr)]


class DocxWriter:
    def __init__(self, pages: Sequence[PageLayout], title: str = "", lang: str = "fr-FR"):
        self.pages = list(pages)
        self.doc = Document()
        self.lang = lang
        first = self.pages[0]
        self.body_size = first.body_size or 11.0
        self.family = first.family or "sans"
        self._prepare(title)

    # ------------------------------------------------------------------ set-up
    def _prepare(self, title: str) -> None:
        doc = self.doc
        body = doc.element.body
        for child in list(body):
            if child.tag != qn("w:sectPr"):
                body.remove(child)

        normal = doc.styles["Normal"]
        normal.font.name = FONTS[self.family]
        normal.font.size = _pt(self.body_size)
        _set_fonts(normal.element.get_or_add_rPr(), FONTS[self.family])
        pf = normal.paragraph_format
        pf.space_before = Pt(0)
        pf.space_after = Pt(0)
        pf.line_spacing = 1.0
        pf.widow_control = False

        # document defaults: font + proofing language
        styles = doc.styles.element
        rpr_default = styles.find(qn("w:docDefaults"))
        if rpr_default is not None:
            rpr = rpr_default.find(qn("w:rPrDefault") + "/" + qn("w:rPr"))
            if rpr is not None:
                _set_fonts(rpr, FONTS[self.family])
                lang = rpr.find(qn("w:lang"))
                if lang is None:
                    lang = OxmlElement("w:lang")
                    rpr.append(lang)
                lang.set(qn("w:val"), self.lang)
                lang.set(qn("w:eastAsia"), self.lang)
            ppr_def = rpr_default.find(qn("w:pPrDefault"))
            if ppr_def is not None:
                rpr_default.remove(ppr_def)

        doc.core_properties.title = title or ""
        doc.core_properties.author = ""
        doc.core_properties.comments = ""

    def _apply_section(self, section, page: PageLayout, body_bottom: float) -> None:
        section.page_width = _pt(page.width)
        section.page_height = _pt(page.height)
        section.left_margin = _pt(page.left)
        section.right_margin = _pt(max(10.0, page.width - page.right))
        section.top_margin = _pt(page.top)
        section.header_distance = _pt(min(page.top, 20.0))
        if page.footer:
            foot_top = min(b.top for b in page.footer)
            foot_bottom = max(b.bottom for b in page.footer)
            section.footer_distance = _pt(max(8.0, page.height - foot_bottom - 1.0))
            section.bottom_margin = _pt(max(14.0, page.height - foot_top + 3.0))
        else:
            # leave slack under the content so a slightly longer line never spills to a new page
            slack = page.height - body_bottom
            section.bottom_margin = _pt(min(max(14.0, slack - 30.0), 60.0))
            section.footer_distance = _pt(10.0)

    # ------------------------------------------------------------------ content
    def write(self, path: str) -> None:
        doc = self.doc
        body_bottom = max(p.bottom for p in self.pages)
        section = doc.sections[0]
        first = self.pages[0]
        self._apply_section(section, first, max(p.bottom for p in self.pages if abs(p.height - first.height) < 2))
        if first.footer:
            footer = section.footer
            footer.is_linked_to_previous = False
            for par in list(footer.paragraphs):
                par._element.getparent().remove(par._element)
            self._write_blocks(footer, first.footer, first.left, first.right, in_cell=False)

        prev: Optional[PageLayout] = None
        for page in self.pages:
            new_page = prev is not None
            if prev is not None and (abs(page.width - prev.width) > 2 or abs(page.height - prev.height) > 2):
                section = doc.add_section(WD_SECTION.NEW_PAGE)
                self._apply_section(section, page, page.bottom)
                new_page = False
            if not page.blocks:
                par = doc.add_paragraph()
                if new_page:
                    par.paragraph_format.page_break_before = True
            else:
                self._write_blocks(doc, page.blocks, page.left, page.right, in_cell=False, page_break=new_page)
            prev = page
        if not doc.paragraphs and not doc.tables:
            doc.add_paragraph()
        doc.save(path)

    def _write_blocks(self, container, blocks: Sequence[Block], left: float, right: float, in_cell: bool, page_break: bool = False, first_par=None) -> None:
        for i, b in enumerate(blocks):
            brk = page_break and i == 0
            reuse = first_par if i == 0 else None
            if isinstance(b, Para):
                self._write_para(container, b, in_cell, brk, reuse)
            elif isinstance(b, PictureBlock):
                self._write_picture(container, b, brk, reuse)
            elif isinstance(b, TableBlock):
                if reuse is not None:
                    reuse._element.getparent().remove(reuse._element)
                if brk or b.space_before > 0.5:
                    spacer = container.add_paragraph()
                    self._tiny(spacer)
                    spacer.paragraph_format.page_break_before = brk
                    # the spacer line itself is about 1.2 pt tall
                    spacer.paragraph_format.space_before = _pt(max(0.0, b.space_before - 1.2))
                self._write_table(container, b, left)
                if in_cell and i == len(blocks) - 1:
                    self._tiny(container.add_paragraph())  # a cell must end with a paragraph

    def _spacer(self, par, width: float) -> None:
        """Hold a column open with a transparent strip.

        Simplified viewers (phone previews) ignore the column widths stored in the file and
        shrink every column to its text; an invisible picture of the right width prevents that.
        Word itself uses the stored widths, where the strip changes nothing."""
        self._tiny(par)
        _add_picture(par.add_run(), io.BytesIO(_spacer_png()), width, 0.75)

    @staticmethod
    def _tiny(par) -> None:
        """Make an empty paragraph as small as possible (1 pt)."""
        ppr = par._p.get_or_add_pPr()
        rpr = OxmlElement("w:rPr")
        for tag in ("w:sz", "w:szCs"):
            sz = OxmlElement(tag)
            sz.set(qn("w:val"), "2")
            rpr.append(sz)
        ppr.append(rpr)
        par.paragraph_format.space_after = Pt(0)
        par.paragraph_format.line_spacing = Pt(1)

    def _write_para(self, container, p: Para, in_cell: bool, page_break: bool = False, reuse=None):
        par = reuse if reuse is not None else container.add_paragraph()
        pf = par.paragraph_format
        pf.alignment = ALIGN.get(p.align, WD_ALIGN_PARAGRAPH.LEFT)
        if abs(p.indent_left) > 0.4:
            pf.left_indent = _pt(p.indent_left)
        right_indent = p.indent_right
        if in_cell and p.align in ("left", "justify") and right_indent < 3.0:
            right_indent = 3.5  # cells carry no padding of their own (see _write_table)
        if abs(right_indent) > 0.4:
            pf.right_indent = _pt(right_indent)
        if abs(p.first_line) > 0.4:
            pf.first_line_indent = _pt(p.first_line)
        pf.space_before = _pt(p.space_before)
        pf.space_after = Pt(0)
        if p.line_pitch:
            pf.line_spacing = _pt(p.line_pitch)
        if page_break:
            pf.page_break_before = True

        for it in p.inlines:
            if isinstance(it, TabMark):
                align = WD_TAB_ALIGNMENT.RIGHT if it.align == "right" else WD_TAB_ALIGNMENT.LEFT
                pf.tab_stops.add_tab_stop(_pt(max(1.0, it.pos)), align, LEADER.get(it.leader, WD_TAB_LEADER.SPACES))

        for it in p.inlines:
            if isinstance(it, Run):
                run = par.add_run(it.text)
                self._format(run, it.bold, it.italic, it.underline, it.size, it.family)
            elif isinstance(it, TabMark):
                run = par.add_run()
                run.add_tab()
                self._format(run, False, False, False, it.size, self.family)
            elif isinstance(it, Break):
                par.add_run().add_break(WD_BREAK.LINE)
            elif isinstance(it, PageNumber):
                fld = OxmlElement("w:fldSimple")
                fld.set(qn("w:instr"), "NUMPAGES" if it.total else "PAGE")
                run = par.add_run("1")
                self._format(run, it.bold, it.italic, False, it.size, it.family)
                par._p.remove(run._r)
                fld.append(run._r)
                par._p.append(fld)
        if not p.inlines and abs(p.size - self.body_size) > 0.3:
            # empty paragraph: keep its height through the paragraph-mark size
            ppr = par._p.get_or_add_pPr()
            rpr = OxmlElement("w:rPr")
            sz = OxmlElement("w:sz")
            sz.set(qn("w:val"), str(int(round(p.size * 2))))
            rpr.append(sz)
            ppr.append(rpr)
        return par

    def _format(self, run, bold: bool, italic: bool, underline: bool, size: float, family: str) -> None:
        if bold:
            run.bold = True
        if italic:
            run.italic = True
        if underline:
            run.underline = True
        if size and abs(size - self.body_size) > 0.2:
            run.font.size = _pt(size)
        if family and family != self.family:
            run.font.name = FONTS.get(family, FONTS["sans"])
            _set_fonts(run._r.get_or_add_rPr(), FONTS.get(family, FONTS["sans"]))

    def _write_picture(self, container, b: PictureBlock, page_break: bool = False, reuse=None):
        par = reuse if reuse is not None else container.add_paragraph()
        self._tiny(par)
        pf = par.paragraph_format
        pf.line_spacing = 1.0  # the line must grow to the picture's height
        pf.alignment = ALIGN.get(b.align, WD_ALIGN_PARAGRAPH.LEFT)
        if abs(b.indent_left) > 0.4:
            pf.left_indent = _pt(b.indent_left)
        pf.space_before = _pt(b.space_before)
        if page_break:
            pf.page_break_before = True
        image = b.image
        buf = io.BytesIO()
        photo = image.mode == "RGB" and image.width * image.height > 700_000
        if photo:
            image.save(buf, "JPEG", quality=86, optimize=True)
        else:
            image.save(buf, "PNG", optimize=True)
        buf.seek(0)
        _add_picture(par.add_run(), buf, b.width, b.height)
        return par

    def _write_table(self, container, tb: TableBlock, left: float) -> None:
        rows, cols = len(tb.ys) - 1, len(tb.xs) - 1
        if rows < 1 or cols < 1:
            return
        if hasattr(container, "add_table") and container.__class__.__name__ in ("_Cell", "_Footer", "_Header"):
            width_total = _pt(tb.xs[-1] - tb.xs[0])
            table = container.add_table(rows, cols, width_total) if container.__class__.__name__ != "_Cell" else container.add_table(rows, cols)
        else:
            table = container.add_table(rows=rows, cols=cols)
        table.autofit = False
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        tbl = table._tbl
        tblPr = tbl.tblPr

        def child(tag: str):
            el = tblPr.find(qn(tag))
            if el is None:
                el = OxmlElement(tag)
                tblPr.append(el)
            return el

        for tag in ("w:tblStyle",):
            el = tblPr.find(qn(tag))
            if el is not None:
                tblPr.remove(el)
        w = child("w:tblW")
        w.set(qn("w:w"), "0")
        w.set(qn("w:type"), "auto")
        ind = child("w:tblInd")
        ind.set(qn("w:w"), str(int(round((tb.xs[0] - left) * 20))))
        ind.set(qn("w:type"), "dxa")
        layout = tblPr.find(qn("w:tblLayout"))
        if layout is not None:
            tblPr.remove(layout)
        # No cell padding: paragraphs carry their own indents, so the table sits at the same
        # place whichever way the reading app measures a table's indent.
        mar = child("w:tblCellMar")
        for side in ("top", "left", "bottom", "right"):
            el = mar.find(qn(f"w:{side}"))
            if el is None:
                el = OxmlElement(f"w:{side}")
                mar.append(el)
            el.set(qn("w:w"), "0")
            el.set(qn("w:type"), "dxa")
        borders = child("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el = borders.find(qn(f"w:{side}"))
            if el is None:
                el = OxmlElement(f"w:{side}")
                borders.append(el)
            if tb.border > 0:
                el.set(qn("w:val"), "single")
                el.set(qn("w:sz"), str(max(2, int(round(tb.border * 8)))))
                el.set(qn("w:space"), "0")
                el.set(qn("w:color"), "000000")
            else:
                el.set(qn("w:val"), "nil")
        # schema order of tblPr children
        order = ["w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize", "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"]
        kids = sorted(list(tblPr), key=lambda e: next((i for i, t in enumerate(order) if e.tag == qn(t)), len(order)))
        for e in list(tblPr):
            tblPr.remove(e)
        for e in kids:
            tblPr.append(e)

        widths = [tb.xs[i + 1] - tb.xs[i] for i in range(cols)]
        grid = tbl.tblGrid
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            gc.set(qn("w:w"), str(int(round(widths[i] * 20))))
        for r in range(rows):
            for c in range(cols):
                table.cell(r, c).width = _pt(widths[c])
        heights = tb.row_min_heights or [0.0] * rows
        for r, h in enumerate(heights[:rows]):
            if h and h > 2:
                table.rows[r].height = _pt(h)
                table.rows[r].height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST

        line_h = 1.15 * self.body_size
        # one spacer per column, in the first cell that covers that column alone
        needs_spacer = {}
        for cell in sorted(tb.cells, key=lambda c: (c.r0, c.c0)):
            if cell.c0 == cell.c1 and cell.c0 not in needs_spacer and cell.r0 < rows and cell.c0 < cols:
                needs_spacer[cell.c0] = cell
        spacer_cells = {id(c) for c in needs_spacer.values()}
        for cell in tb.cells:
            if cell.r0 >= rows or cell.c0 >= cols:
                continue
            target = table.cell(cell.r0, cell.c0)
            if cell.r1 > cell.r0 or cell.c1 > cell.c0:
                target = target.merge(table.cell(min(cell.r1, rows - 1), min(cell.c1, cols - 1)))
            if cell.valign == "center":
                target.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            elif cell.valign == "bottom":
                target.vertical_alignment = WD_ALIGN_VERTICAL.BOTTOM
            first = target.paragraphs[0]
            cx0, cx1 = tb.xs[cell.c0], tb.xs[min(cell.c1, cols - 1) + 1]
            if id(cell) in spacer_cells and cx1 - cx0 > 12:
                self._spacer(first, cx1 - cx0 - 4.0)
                first = target.add_paragraph()
                if cell.blocks and getattr(cell.blocks[0], "space_before", 0) > 1.2:
                    cell.blocks[0].space_before -= 1.2  # the spacer line is about 1.2 pt tall
            if cell.blocks:
                self._write_blocks(target, cell.blocks, cx0, cx1, in_cell=True, first_par=first)
            else:
                # An empty box is there to be written in. Real blank lines keep its height in
                # every app, including the phone viewers that ignore minimum row heights.
                height = sum(heights[cell.r0 : cell.r1 + 1]) if heights else 0.0
                extra = int(height // line_h) - 1 if tb.border > 0 else 0
                first.paragraph_format.left_indent = Pt(5.4)
                first.paragraph_format.right_indent = Pt(5.4)
                for _ in range(max(0, min(extra, 60))):
                    par = target.add_paragraph()
                    par.paragraph_format.left_indent = Pt(5.4)
                    par.paragraph_format.right_indent = Pt(5.4)


def write_docx(pages: Sequence[PageLayout], path: str, title: str = "", lang: str = "fr-FR") -> None:
    DocxWriter(pages, title=title, lang=lang).write(path)
