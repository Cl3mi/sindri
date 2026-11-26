"""Typed primitives of one feedback page and the links between them.

All coordinates are PDF points in page space. Tuples, not fitz objects, so
everything serialises with dataclasses.asdict.
"""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

Pt = Tuple[float, float]
Rect = Tuple[float, float, float, float]


@dataclass
class Comment:
    """One remark: red text spans merged into a block."""
    id: str
    text: str
    bbox: Rect
    n_spans: int = 1


@dataclass
class Balloon:
    """One of OUR balloons (blue number + circle + optional leader)."""
    pos: int
    centre: Pt
    radius: float
    leader_end: Optional[Pt] = None


@dataclass
class Mark:
    """One red annotation. arrow: points = [tail, head]; line: [a, b];
    ink: all stroke points flattened, strokes kept separately."""
    id: str
    kind: str                      # arrow | line | rect | circle | ink
    points: List[Pt]
    rect: Rect
    strokes: List[List[Pt]] = field(default_factory=list)


@dataclass
class Cross:
    id: str
    mark_ids: List[str]
    rect: Rect
    segments: List[Tuple[Pt, Pt]] = field(default_factory=list)  # the strokes, for small crosses


@dataclass
class Link:
    id: str
    comment_id: Optional[str]
    mark_ids: List[str]
    balloon_pos: List[int]
    method: str        # cross|arrow|leader|nearest_unique|ambiguous|no_remark|nearest_balloon|unanchored
    verdict: str = ""  # discard | ignore_region | ""
    ambiguous: bool = False
    candidates: List[str] = field(default_factory=list)
    balloon_candidates: List[int] = field(default_factory=list)  # tied balloons of an ambiguous head
    region: Optional[Rect] = None


@dataclass
class PageMarks:
    comments: List[Comment] = field(default_factory=list)
    balloons: List[Balloon] = field(default_factory=list)
    marks: List[Mark] = field(default_factory=list)
    unused_annots: List[str] = field(default_factory=list)
    n_red_spans: int = 0
    n_annots: int = 0
    unmatched_blue_digits: int = 0
    rotation: int = 0
    n_pages: int = 1
    red_drawing_spans_dropped: int = 0     # red text the original drawing itself carries
    red_text_unverified: bool = False      # no original to compare red text against
