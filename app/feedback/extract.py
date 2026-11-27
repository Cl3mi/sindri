"""Read one marked-up feedback page into typed primitives. No linking rules.

What the page holds (measured on the client's returned files):
* the client's remarks are RED text spans in the page content;
* our balloons are BLUE: a number span inside a circle path, plus a leader
  line from the rim (app/pipeline/ballooned_pdf.py draws them);
* every client mark is a red annotation: Line (arrowhead or none), Square,
  Circle, Ink.
"""
import re
from math import hypot

import fitz

from .geom import centre, union
from .model import Balloon, Comment, Mark, PageMarks

# Our export's balloon style: the colour is copied from app/pipeline/
# ballooned_pdf.py (_BLUE), the radius from app/pipeline/balloon_style.py
# (_DEFAULTS, _CLAMP). app/feedback must not import app.pipeline; the tests draw
# balloons with the real renderer and pin the radius range, so a drift there
# fails here instead of finding nothing.
OUR_BLUE = (0.0, 0.3, 0.8)
BLUE_TOL = 0.12        # per channel; tight so cyan CAD layers are not 'our blue'
BALLOON_RADIUS = 9.0
RADIUS_TOL = 1.5       # a circle within BALLOON_RADIUS_RANGE +- this is one of our balloons
# Balloons scale with the sheet since F2 (app/pipeline/balloon_style.py:
# 9 pt at the reference format, factor clamped to [0.75, 2]). This package
# must not import app.pipeline, so it accepts the whole range; the blue
# colour test still keeps other circles out.
BALLOON_RADIUS_RANGE = (BALLOON_RADIUS * 0.75, BALLOON_RADIUS * 2.0)
RIM_TOL = 1.5          # a leader starts on the rim: |distance to centre - r| below this
DRAWING_SPAN_TOL = 2.0  # a red span this close (centre to centre) to the same text on the original is drawing content
LINE_GAP_FACTOR = 1.5  # spans stack into one remark when the vertical gap < this x line height

# Recorded in every marks file (report.thresholds); a test fails when a new
# numeric constant here is left out, so a knob cannot go unrecorded.
EXTRACT_THRESHOLDS = {"OUR_BLUE": list(OUR_BLUE), "BLUE_TOL": BLUE_TOL,
                      "BALLOON_RADIUS": BALLOON_RADIUS,
                      "BALLOON_RADIUS_RANGE": BALLOON_RADIUS_RANGE, "RADIUS_TOL": RADIUS_TOL,
                      "RIM_TOL": RIM_TOL, "LINE_GAP_FACTOR": LINE_GAP_FACTOR,
                      "DRAWING_SPAN_TOL": DRAWING_SPAN_TOL}


def colour_family(rgb):
    """'red' (r > 0.6, g and b < 0.4), 'blue' (every channel within BLUE_TOL of
    OUR_BLUE), 'none' (no colour) or 'other'."""
    if not rgb:
        return "none"
    r, g, b = rgb[:3]
    if r > 0.6 and g < 0.4 and b < 0.4:
        return "red"
    if all(abs(v - t) <= BLUE_TOL for v, t in zip((r, g, b), OUR_BLUE)):
        return "blue"
    return "other"


def _to_rgb(c):
    """Annotation colours live in the annotation's own colour space: 1 component
    is grey, 3 RGB, 4 CMYK. Normalise to RGB, or None when there is no colour."""
    if not c:
        return None
    if len(c) == 1:
        return (c[0], c[0], c[0])
    if len(c) == 4:
        C, M, Y, K = c
        return ((1 - C) * (1 - K), (1 - M) * (1 - K), (1 - Y) * (1 - K))
    if len(c) >= 3:
        return tuple(c[:3])
    return None


def _span_rgb(c):
    return (((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, (c & 255) / 255.0)


def _spans(page):
    red, blue = [], []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                text = s["text"].strip()
                if not text:
                    continue
                fam = colour_family(_span_rgb(s["color"]))
                item = (text, tuple(s["bbox"]))
                if fam == "red":
                    red.append(item)
                elif fam == "blue":
                    blue.append(item)
    return red, blue


def red_spans(page):
    """The (text, bbox) of every red span on a page; the original drawing's list
    is what `extract_page(original_red=...)` filters the feedback page against."""
    return _spans(page)[0]


def drop_drawing_spans(spans, original_spans):
    """-> (kept, n_dropped). A red span that matches one on the ORIGINAL drawing
    (same text, bbox centres within DRAWING_SPAN_TOL) is the drawing's own red
    text, not a client remark. Each original span is used once. Pure: no files."""
    pool = list(original_spans)
    kept, dropped = [], 0
    for text, bb in spans:
        mx, my = centre(bb)
        hit = next((i for i, (ot, ob) in enumerate(pool)
                    if ot == text and hypot(centre(ob)[0] - mx, centre(ob)[1] - my) <= DRAWING_SPAN_TOL),
                   None)
        if hit is None:
            kept.append((text, bb))
        else:
            pool.pop(hit)
            dropped += 1
    return kept, dropped


def _joins(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    h = max(ay1 - ay0, by1 - by0)
    x_ov = min(ax1, bx1) - max(ax0, bx0)
    y_ov = min(ay1, by1) - max(ay0, by0)
    if y_ov > 0:                      # same line: join across a gap under one line height
        return -x_ov < h
    v_gap = max(by0 - ay1, ay0 - by1)
    return x_ov > 0 and v_gap < LINE_GAP_FACTOR * h


def merge_spans(spans):
    """Union-find red spans into remark blocks; ids c1.. in reading order."""
    n = len(spans)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if _joins(spans[i][1], spans[j][1]):
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(spans[i])
    blocks = []
    for members in groups.values():
        members.sort(key=lambda s: (s[1][1], s[1][0]))
        lines = []  # [bottom_y, [(x0, text), ...]]
        for text, bb in members:
            if lines and bb[1] < lines[-1][0] - 0.5 * (bb[3] - bb[1]):
                lines[-1][1].append((bb[0], text))
                lines[-1][0] = max(lines[-1][0], bb[3])
            else:
                lines.append([bb[3], [(bb[0], text)]])
        text = "\n".join(" ".join(t for _, t in sorted(ts)) for _, ts in lines)
        blocks.append((text, union(bb for _, bb in members), len(members)))
    blocks.sort(key=lambda b: (b[1][1], b[1][0]))
    return [Comment(id=f"c{i + 1}", text=t, bbox=bb, n_spans=k)
            for i, (t, bb, k) in enumerate(blocks)]


def _blue_geometry(page):
    """Our balloon circles (blue paths made only of curves, square bbox) and
    every blue straight segment (leader candidates)."""
    circles, segments = [], []
    for d in page.get_drawings():
        if colour_family(d.get("color")) != "blue":
            continue
        items, r = d["items"], d["rect"]
        if items and all(it[0] == "c" for it in items) and abs(r.width - r.height) < 1.0:
            circles.append(((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0, r.width / 2.0))
        for it in items:
            if it[0] == "l":
                segments.append(((it[1].x, it[1].y), (it[2].x, it[2].y)))
    return circles, segments


def _balloons(page, blue_spans):
    """Our balloons: a blue number inside a blue circle in OUR radius range. A number
    with no such circle is counted, never guessed at (the span centre is 2-3 pt
    off the true centre, so a guess would also lose the leader)."""
    circles, segments = _blue_geometry(page)
    found, unmatched = [], 0   # (pos, cx, cy, r)
    for text, bb in blue_spans:
        if not re.fullmatch(r"[0-9]+", text):
            continue
        mid = centre(bb)
        circ = next((c for c in circles
                     if (BALLOON_RADIUS_RANGE[0] - RADIUS_TOL <= c[2]
                         <= BALLOON_RADIUS_RANGE[1] + RADIUS_TOL)
                     and hypot(c[0] - mid[0], c[1] - mid[1]) <= c[2]), None)
        if circ is None:
            unmatched += 1
            continue
        found.append((int(text),) + circ)
    # Leaders are assigned across ALL balloons at once. The exporter draws a
    # leader from the rim outwards, so a segment belongs to the balloon whose
    # rim its START lies on; its far end may well touch a neighbour's rim (that
    # is how a leaderless neighbour used to steal it). Each segment is claimed
    # once, best rim fit first, and a balloon takes at most one.
    cands = []
    for bi, (_, cx, cy, r) in enumerate(found):
        for si, (a, b) in enumerate(segments):
            dev = abs(hypot(a[0] - cx, a[1] - cy) - r)
            if dev <= RIM_TOL and hypot(b[0] - cx, b[1] - cy) > r + RIM_TOL:
                cands.append((dev, si, bi))
    ends, used = {}, set()
    for dev, si, bi in sorted(cands):
        if bi not in ends and si not in used:
            ends[bi] = segments[si][1]
            used.add(si)
    out = [Balloon(pos=pos, centre=(cx, cy), radius=r, leader_end=ends.get(bi))
           for bi, (pos, cx, cy, r) in enumerate(found)]
    return out, unmatched


def _marks(page):
    """Red annotations -> Marks (ids m1.. in annotation order); anything else
    is listed as 'a<n>:<Subtype>' so the report can account for it. A line with
    arrowheads at BOTH ends (or neither) has no direction, so it is a plain
    'line' by design."""
    marks, unused = [], []
    for i, a in enumerate(page.annots() or []):
        name = a.type[1]
        if colour_family(_to_rgb((a.colors or {}).get("stroke"))) != "red":
            unused.append(f"a{i + 1}:{name}")
            continue
        mid, rect = f"m{len(marks) + 1}", tuple(a.rect)
        if name == "Line":
            v = [tuple(p) for p in a.vertices]
            start_head, end_head = (e != fitz.PDF_ANNOT_LE_NONE for e in a.line_ends)
            if end_head and not start_head:
                marks.append(Mark(mid, "arrow", [v[0], v[1]], rect))
            elif start_head and not end_head:
                marks.append(Mark(mid, "arrow", [v[1], v[0]], rect))
            else:
                marks.append(Mark(mid, "line", [v[0], v[1]], rect))
        elif name == "Square":
            marks.append(Mark(mid, "rect", [], rect))
        elif name == "Circle":
            marks.append(Mark(mid, "circle", [], rect))
        elif name == "Ink":
            strokes = [[tuple(p) for p in s] for s in a.vertices]
            marks.append(Mark(mid, "ink", [p for s in strokes for p in s], rect, strokes))
        else:
            unused.append(f"a{i + 1}:{name}")
    return marks, unused


def extract_page(page, original_red=None) -> PageMarks:
    """One page -> its remarks, our balloons and the client's red marks.
    `original_red` is red_spans() of the original drawing's page, or None when
    no original was found, in which case the result says red text is unverified."""
    red, blue = _spans(page)
    dropped = 0
    if original_red is not None:
        red, dropped = drop_drawing_spans(red, original_red)
    marks, unused = _marks(page)
    balloons, unmatched = _balloons(page, blue)
    return PageMarks(comments=merge_spans(red), balloons=balloons,
                     unmatched_blue_digits=unmatched,
                     marks=marks, unused_annots=unused, n_red_spans=len(red),
                     n_annots=len(marks) + len(unused), rotation=page.rotation,
                     n_pages=page.parent.page_count if page.parent else 1,
                     red_drawing_spans_dropped=dropped, red_text_unverified=original_red is None)
