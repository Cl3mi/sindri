"""CPU feasibility count for text-detector proposals (arm B), before any tray
pricing or GPU is spent.

Registrations: docs/plans/2026-12-04-paddle-proposals-registration.md (arm B)
and 2026-12-05-proposal-filter-registration.md (B-filter). September asked this
of tesseract (6 of 58 isolated dev misses covered, NO-GO; the reverted
d58e890). Arm B asks it of Paddle's page-level detection, through the SAME
dimension-line filter, so the detector is the only variable.

For each scored document: render the ORIGINAL at the dump's scale, mask the
CV-found legend and title block the way extract() does (the VLM notes locator
is skipped, so `far_from_gold` is an upper bound), find dimension-shaped lines
in two orientations, and split them: a line touching a box the pipeline already
has (a balloon OR a tray suggestion) calibrates the drawing's callout height,
any other line is a proposal. Count how many misses get a proposal inside the
match gate, unfiltered and under every subset of the B-filter rules. Counts
only."""
import itertools
import math
import statistics
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PIL import Image

from app.eval.dump import to_points
from app.eval.models import MatchParams
from app.eval.score import _center_pt, _reconcile_pos
from app.eval.second_read import _PAGE_TOL, _SCALE_TOL
from app.pipeline.render import render_page

Box = Tuple[int, int, int, int]
Line = Tuple[Box, str, float]     # (page-pixel box, text, source's 0-1 score)
SOURCES = ("tesseract", "paddle")

# September's filter (ece69a3), unchanged: a callout, not a sentence, a part
# number or a hatch pattern.
_MAX_CHARS = 24
_MAX_DIGIT_RUN = 6
_MIN_H, _MAX_H = 12, 120      # render px; the SHORT side is the text height
_TESS_MIN_CONF = 50.0         # tesseract word confidence, 0-100
_TESS_CONFIG = "--psm 11"     # sparse text: anywhere on the page, no layout

# B-filter rules, in the registration's order; a subset's name joins them so.
RULES = ("parses", "confident", "callout_height", "in_view", "not_boxed")
_MIN_SCORE = 0.90
_HEIGHT_BAND = (0.75, 1.33)
_MIN_CALIBRATION = 3
_MAX_LETTERS = 2
# Registered selection rule (B-filter §3).
_MAX_FAR_PER_DOC = 20.0
_MIN_COVERED_FRAC = 0.20


def _short_side(box) -> float:
    return min(box[2] - box[0], box[3] - box[1])


def dimension_lines(lines: Sequence[Line]) -> List[Line]:
    out = []
    for box, text, score in lines:
        digits = [len(run) for run in _digit_runs(text)]
        if not digits or len(text) > _MAX_CHARS or max(digits) > _MAX_DIGIT_RUN:
            continue
        if not _MIN_H <= _short_side(box) <= _MAX_H:
            continue
        out.append((tuple(box), text, score))
    return out


def _digit_runs(text: str) -> List[str]:
    runs, cur = [], ""
    for ch in text:
        if ch.isdigit():
            cur += ch
        elif cur:
            runs.append(cur)
            cur = ""
    return runs + ([cur] if cur else [])


def unrotate_box(box: Box, orig_w: int) -> Box:
    """Box in the rotate(90, expand=True) image -> box in the original.
    Forward: (x, y) -> (y, W - x); so rotated (xr, yr) -> (W - yr, xr)."""
    xr0, yr0, xr1, yr1 = box
    return (orig_w - yr1, xr0, orig_w - yr0, xr1)


def _touches(a: Box, b: Box, margin: int) -> bool:
    return not (a[2] < b[0] - margin or a[0] > b[2] + margin
                or a[3] < b[1] - margin or a[1] > b[3] + margin)


def not_covered(cands: Sequence[Box], existing: Sequence[Box],
                margin: int = 8) -> List[Box]:
    """Candidates touching no existing box grown by `margin`: a value the
    pipeline already put in front of the reviewer needs no proposal."""
    return [c for c in cands if not any(_touches(c, e, margin) for e in existing)]


def _iou(a: Box, b: Box) -> float:
    ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)
    return inter / union if union > 0 else 0.0


def _dedupe(lines: Sequence[Line], iou: float = 0.5) -> List[Line]:
    """First wins; later lines overlapping a kept one past `iou` are dropped.
    Tiles and the two orientations find the same line more than once."""
    kept: List[Line] = []
    for ln in lines:
        if all(_iou(ln[0], k[0]) < iou for k in kept):
            kept.append(ln)
    return kept


def tesseract_lines(image: Image.Image) -> List[Line]:
    """Tesseract words grouped into its own lines (block, par, line); a line's
    score is its words' mean confidence on Paddle's 0-1 scale."""
    import pytesseract
    data = pytesseract.image_to_data(image, lang="deu+eng", config=_TESS_CONFIG,
                                     output_type=pytesseract.Output.DICT)
    lines: Dict[tuple, List[int]] = {}
    confs: Dict[int, float] = {}
    for i, text in enumerate(data["text"]):
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            continue
        if not str(text).strip() or conf < _TESS_MIN_CONF:
            continue
        confs[i] = conf
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(i)
    out = []
    for key in sorted(lines):
        idx = lines[key]
        x0 = min(data["left"][i] for i in idx)
        y0 = min(data["top"][i] for i in idx)
        x1 = max(data["left"][i] + data["width"][i] for i in idx)
        y1 = max(data["top"][i] + data["height"][i] for i in idx)
        out.append(((x0, y0, x1, y1),
                    " ".join(str(data["text"][i]).strip() for i in idx),
                    round(sum(confs[i] for i in idx) / len(idx) / 100.0, 4)))
    return out


def _starts(n: int, tile: int, step: int) -> List[int]:
    if n <= tile:
        return [0]
    return list(range(0, n - tile, step)) + [n - tile]


def paddle_lines(image: Image.Image, backend, tile: int = 1600,
                 overlap: int = 200) -> List[Line]:
    """Paddle's detected lines over overlapping tiles, in page pixels. Paddle
    downsizes a whole drawing to its detector's side limit, which shrinks
    callout text below what it can find; a tile keeps full resolution, and the
    overlap keeps a line on a tile edge whole in at least one tile."""
    step = tile - overlap
    w, h = image.size
    found = []
    for ty in _starts(h, tile, step):
        for tx in _starts(w, tile, step):
            crop = image.crop((tx, ty, min(w, tx + tile), min(h, ty + tile)))
            for (x0, y0, x1, y1), text, score in backend.detect_lines(crop):
                found.append(((x0 + tx, y0 + ty, x1 + tx, y1 + ty), text, score))
    return _dedupe(found)


def collect_lines(image: Image.Image, line_fn: Callable) -> List[Line]:
    """Dimension-shaped lines, read upright and rotated 90 degrees (a source
    may only recognise horizontal text), one per line, in page pixels."""
    w = image.width
    lines = dimension_lines(line_fn(image))
    lines += [(unrotate_box(b, w), t, s) for b, t, s in
              dimension_lines(line_fn(image.rotate(90, expand=True)))]
    return _dedupe(lines)


# ---- B-filter rules ----------------------------------------------------------

def rule_parses(text: str) -> bool:
    """A nominal parses AND at most two letters are left once MIN/MAX are gone
    (Amendment 1: parse_value finds a nominal in 'Blatt 2' or 'ISO 1302')."""
    from app.pipeline.parser import parse_value
    from app.pipeline.scan_text import (_LIMIT, normalize_scan_text, scan_hint,
                                        split_count)
    t, _count = split_count(normalize_scan_text(text))
    if not parse_value(t, hint=scan_hint(t)).nominal:
        return False
    return sum(ch.isalpha() for ch in _LIMIT.sub(" ", t)) <= _MAX_LETTERS


@dataclass
class DocContext:
    """What the rules know about one drawing. None / [] means the drawing gave
    the rule nothing to judge by, and the rule then keeps every line."""
    height: Optional[float] = None
    views: List[Box] = field(default_factory=list)
    rects: list = field(default_factory=list)


def calibration_height(lines: Sequence[Line], existing: Sequence[Box],
                       margin: int = 8) -> Optional[float]:
    """Median text height of the lines on boxes the pipeline already has: the
    drawing's own callout height, found without gold."""
    on = [_short_side(b) for b, _t, _s in lines
          if any(_touches(b, e, margin) for e in existing)]
    return float(statistics.median(on)) if len(on) >= _MIN_CALIBRATION else None


def passes(line: Line, ctx: DocContext) -> Dict[str, bool]:
    from app.pipeline.boxes import in_plain_rectangle
    box, text, score = line
    cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
    lo, hi = _HEIGHT_BAND
    # A NaN score fails: `>=` against NaN is False, which is the safe side.
    return {
        "parses": rule_parses(text),
        "confident": math.isfinite(score) and score >= _MIN_SCORE,
        "callout_height": (ctx.height is None
                           or lo <= _short_side(box) / ctx.height <= hi),
        "in_view": (not ctx.views
                    or any(v[0] <= cx <= v[2] and v[1] <= cy <= v[3]
                           for v in ctx.views)),
        "not_boxed": not in_plain_rectangle(box, ctx.rects),
    }


def _subsets() -> List[Tuple[str, ...]]:
    return [c for n in range(1, len(RULES) + 1)
            for c in itertools.combinations(RULES, n)]


def select_filter(filters: Dict[str, Dict], isolated: int) -> Optional[str]:
    """The registered rule: among subsets with at most 20 far proposals per
    drawing that still cover >= 20% of isolated misses, the most covered;
    ties to lower far-per-doc, then to fewer rules."""
    eligible = [(name, f) for name, f in filters.items()
                if f["far_per_doc"] is not None
                and f["far_per_doc"] <= _MAX_FAR_PER_DOC
                and f["isolated_covered"] >= _MIN_COVERED_FRAC * isolated]
    if not eligible:
        return None
    return min(eligible, key=lambda nf: (-nf[1]["isolated_covered"],
                                         nf[1]["far_per_doc"],
                                         nf[0].count("+")))[0]


# ---- counting ------------------------------------------------------------------

def count_doc(dump, gold, score, proposals_px: Sequence[Box],
              params: MatchParams) -> Dict[str, int]:
    """Counting core; geometry exactly as score_doc's miss diagnosis."""
    rect_for_diag = (gold.page_rect if params.reconcile_frames == "none"
                     else dump.page_rect)
    diag = math.dist(rect_for_diag[:2], rect_for_diag[2:])

    def gold_pos(g):
        return _reconcile_pos(g.position_pt, gold.page_rect, dump.page_rect,
                              params.reconcile_frames)

    def near(pos, pts):
        return any(math.dist(pos, p) / diag <= params.max_geo_frac for p in pts)

    scored = [g for g in gold.characteristics
              if getattr(g, "kind", "dimension") in params.score_kinds]
    pred_c = [_center_pt(c, dump) for c in dump.result.characteristics
              if c.target_region is not None]
    tray_c = [_center_pt(c, dump) for c in dump.result.suggestions
              if c.target_region is not None]
    prop_c = [((p[0] + p[2]) / 2.0, (p[1] + p[3]) / 2.0)
              for p in (to_points(b, dump.scale, dump.page_rect)
                        for b in proposals_px)]
    missed = set(score.missed_balloons)
    isolated, contended = [], []
    for g in scored:
        pos = gold_pos(g)
        if g.balloon not in missed or pos is None:
            continue
        (contended if near(pos, pred_c) else isolated).append(pos)
    # Identity gate: the same predicate score_doc uses, so the same counts. A
    # real raise, which survives `python -O`.
    if (len(isolated), len(contended)) != (score.missed_isolated,
                                           score.missed_contended):
        raise AssertionError("isolated/contended sets drifted from score_doc")

    out = {"isolated": len(isolated),
           "isolated_covered": sum(near(p, prop_c) for p in isolated),
           "contended": len(contended),
           "contended_covered": sum(near(p, prop_c) for p in contended),
           "isolated_near_tray": sum(near(p, tray_c) for p in isolated),
           "proposals": len(prop_c), "near_unmatched_gold": 0,
           "near_matched_gold": 0, "far_from_gold": 0}
    matched = {p.gold_balloon for p in score.pairs}
    located = [(g.balloon, gold_pos(g)) for g in scored if gold_pos(g) is not None]
    for pc in prop_c:
        hits = [b for b, pos in located if math.dist(pc, pos) / diag <= params.max_geo_frac]
        if not hits:
            out["far_from_gold"] += 1
        elif any(b not in matched for b in hits):
            out["near_unmatched_gold"] += 1
        else:
            out["near_matched_gold"] += 1
    return out


def _context(page: Image.Image, lines, existing, scale: float) -> DocContext:
    """The drawing-level evidence the rules use, from the UNMASKED page, as
    the pipeline computes views and plain rectangles."""
    from app.pipeline import title_block as tb
    from app.pipeline.boxes import find_plain_rectangles
    from app.pipeline.views import ink_views
    tbr = tb.locate_title_block(page)
    title_box = tuple(tbr.outer_box) if tbr is not None else None
    try:
        views = [tuple(v) for v in ink_views(page, title_box, scale)]
    except Exception:
        # Never fatal, as in extract(): no views means the rule keeps all.
        views = []
    return DocContext(height=calibration_height(lines, existing),
                      views=views, rects=find_plain_rectangles(page))


def _mask(image: Image.Image) -> Image.Image:
    from app.pipeline import marks_block as mb, title_block as tb
    masked = image
    legend = mb.locate_marks_block(image)
    if legend is not None:
        masked = mb.mask_region(masked, legend)
    tbr = tb.locate_title_block(image)
    if tbr is not None:
        masked = tb.mask_region(masked, tbr)
    return masked


def _frac(num, den):
    return round(num / den, 4) if den else None


def _add(total: Dict, counts: Dict) -> None:
    for k, v in counts.items():
        total[k] = total.get(k, 0) + v


def _finish(t: Dict, docs: int) -> Dict:
    t["isolated_covered_frac"] = _frac(t.get("isolated_covered", 0),
                                       t.get("isolated", 0))
    t["contended_covered_frac"] = _frac(t.get("contended_covered", 0),
                                        t.get("contended", 0))
    t["far_per_doc"] = _frac(t.get("far_from_gold", 0), docs)
    return t


def proposal_check(dumps, golds, scores, drawings: Dict[str, Path], params,
                   lines_fn: Callable, source: str) -> Dict:
    """Totals over every scored document. `lines_fn(image)` returns
    dimension-shaped Lines in the image's pixels (collect_lines over a
    source); `drawings` maps doc id to its original."""
    total: Dict = {"source": source, "docs": 0, "no_drawing": 0,
                   "scale_mismatch": 0, "page_mismatch": 0}
    subsets = _subsets()
    filters: Dict[str, Dict] = {"+".join(s): {} for s in subsets}
    for s in scores:
        dump, gold = dumps[s.doc_id], golds[s.doc_id]
        if s.doc_id not in drawings:
            total["no_drawing"] += 1
            continue
        scale = dump.result.render_scale or dump.scale
        with tempfile.TemporaryDirectory() as tmp:
            r = render_page(drawings[s.doc_id], dpi=scale * 72.0, out_dir=Path(tmp))
            if abs(r.scale - scale) > _SCALE_TOL * scale:
                total["scale_mismatch"] += 1
                continue
            if any(abs(a - b) > _PAGE_TOL for a, b in zip(r.page_rect, dump.page_rect)):
                total["page_mismatch"] += 1
                continue
            with Image.open(r.png_path) as im:
                page = im.convert("RGB")
        existing = [c.target_region for c in
                    list(dump.result.characteristics) + list(dump.result.suggestions)
                    if c.target_region is not None]
        lines = lines_fn(_mask(page))
        proposals = [ln for ln in lines
                     if not any(_touches(ln[0], e, 8) for e in existing)]
        ctx = _context(page, lines, existing, scale)
        verdicts = [passes(ln, ctx) for ln in proposals]
        _add(total, count_doc(dump, gold, s, [ln[0] for ln in proposals], params))
        for subset in subsets:
            kept = [ln[0] for ln, v in zip(proposals, verdicts)
                    if all(v[r] for r in subset)]
            _add(filters["+".join(subset)], count_doc(dump, gold, s, kept, params))
        total["docs"] += 1
    _finish(total, total["docs"])
    for f in filters.values():
        _finish(f, total["docs"])
    total["filters"] = filters
    total["selected"] = (select_filter(filters, total.get("isolated", 0))
                         if total["docs"] else None)
    return total
