"""Data model shared by the PDF/scan -> Word engine.

All coordinates are in PDF points (1/72 inch), origin at the top-left of the page.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Union

from PIL import Image


# --------------------------------------------------------------------------- raw
@dataclass
class Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float = 0.0          # font size in points (0 = not known yet)
    bold: bool = False
    italic: bool = False
    underline: bool = False
    family: str = "sans"       # sans | serif | mono
    conf: float = 100.0        # OCR confidence (100 for real text)
    glued: bool = False        # True when there is no space before this word
    stroke: float = 0.0        # OCR only: stroke width / em, used to detect bold

    @property
    def cy(self) -> float:
        return (self.top + self.bottom) / 2.0

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def width(self) -> float:
        return self.x1 - self.x0


@dataclass
class Leader:
    """A row of dots or a ruled line meant to be written on."""

    x0: float
    x1: float
    y: float                   # baseline of the dots / position of the rule
    style: str = "dot"         # dot | line


@dataclass
class Rule:
    """A horizontal line that is not part of a table."""

    x0: float
    x1: float
    y: float
    thickness: float = 0.5


@dataclass
class Box:
    x0: float
    top: float
    x1: float
    bottom: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.bottom - self.top

    def contains(self, x: float, y: float, pad: float = 0.0) -> bool:
        return self.x0 - pad <= x <= self.x1 + pad and self.top - pad <= y <= self.bottom + pad


@dataclass
class TableBox(Box):
    cells: List[Box] = field(default_factory=list)
    border: float = 0.5        # line thickness in points


@dataclass
class PictureBox(Box):
    image: Optional[Image.Image] = None
    background: bool = False   # True when text is printed over it


@dataclass
class RawPage:
    width: float
    height: float
    words: List[Word] = field(default_factory=list)
    leaders: List[Leader] = field(default_factory=list)
    rules: List[Rule] = field(default_factory=list)
    tables: List[TableBox] = field(default_factory=list)
    pictures: List[PictureBox] = field(default_factory=list)
    scanned: bool = False


# ------------------------------------------------------------------------ layout
@dataclass
class Run:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False
    size: float = 11.0
    family: str = "sans"


@dataclass
class TabMark:
    """A tab character inside a paragraph; `stop` describes where it lands."""

    pos: float                 # distance from the left edge of the container, in points
    align: str = "left"        # left | right
    leader: str = "none"       # none | dot | line
    size: float = 11.0


@dataclass
class Break:
    """A manual line break inside a paragraph."""


@dataclass
class PageNumber:
    """The current page number (a Word field); `total` gives the page count instead."""

    total: bool = False
    bold: bool = False
    italic: bool = False
    size: float = 11.0
    family: str = "sans"


Inline = Union[Run, TabMark, Break, PageNumber]


@dataclass
class Para:
    inlines: List[Inline] = field(default_factory=list)
    align: str = "left"        # left | center | right | justify
    indent_left: float = 0.0
    indent_right: float = 0.0
    first_line: float = 0.0
    space_before: float = 0.0
    line_pitch: Optional[float] = None   # exact distance between baselines, None = single
    size: float = 11.0
    x0: float = 0.0
    x1: float = 0.0
    top: float = 0.0
    bottom: float = 0.0
    page_field: bool = False   # paragraph is a page number

    @property
    def text(self) -> str:
        return "".join(i.text for i in self.inlines if isinstance(i, Run))


@dataclass
class Cell:
    r0: int
    c0: int
    r1: int                    # inclusive
    c1: int                    # inclusive
    blocks: List["Block"] = field(default_factory=list)
    valign: str = "top"


@dataclass
class TableBlock:
    xs: List[float]            # column boundaries (len = columns + 1)
    ys: List[float]            # row boundaries (len = rows + 1)
    cells: List[Cell] = field(default_factory=list)
    border: float = 0.5        # 0 = invisible layout table
    space_before: float = 0.0
    top: float = 0.0
    bottom: float = 0.0
    x0: float = 0.0
    x1: float = 0.0
    row_min_heights: Optional[List[float]] = None


@dataclass
class PictureBlock:
    image: Image.Image
    width: float               # points
    height: float
    align: str = "left"
    indent_left: float = 0.0
    space_before: float = 0.0
    x0: float = 0.0
    x1: float = 0.0
    top: float = 0.0
    bottom: float = 0.0


Block = Union[Para, TableBlock, PictureBlock]


@dataclass
class PageLayout:
    width: float
    height: float
    blocks: List[Block] = field(default_factory=list)
    footer: List[Block] = field(default_factory=list)
    left: float = 56.7         # content bounds (points)
    right: float = 538.6
    top: float = 56.7
    bottom: float = 785.0
    body_size: float = 11.0
    family: str = "sans"
    scanned: bool = False
