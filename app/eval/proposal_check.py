"""CPU feasibility count for text-detector proposals (arm B), before any tray
pricing or GPU is spent.

Registration: docs/plans/2026-12-04-paddle-proposals-registration.md. September
asked this of tesseract (6 of 58 isolated dev misses covered, NO-GO; the
reverted d58e890). Arm B asks it of Paddle's page-level detection, through the
SAME dimension-line filter, so the detector is the only variable.

For each scored document: render the ORIGINAL at the dump's scale, mask the
CV-found legend and title block the way extract() does (the VLM notes locator
is skipped, so `far_from_gold` is an upper bound), propose dimension-shaped
lines in two orientations, drop those touching a box the pipeline already has
(a balloon OR a tray suggestion), and count how many misses get a proposal
inside the match gate. Counts only."""
import math
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Sequence, Tuple

from PIL import Image

from app.eval.dump import to_points
from app.eval.models import MatchParams
from app.eval.score import _center_pt, _reconcile_pos
from app.eval.second_read import _PAGE_TOL, _SCALE_TOL
from app.pipeline.render import render_page

Box = Tuple[int, int, int, int]
SOURCES = ("tesseract", "paddle")

# September's filter (ece69a3), unchanged: a callout, not a sentence, a part
# number or a hatch pattern.
_MAX_CHARS = 24
_MAX_DIGIT_RUN = 6
_MIN_H, _MAX_H = 12, 120      # render px; the SHORT side is the text height
_TESS_MIN_CONF = 50.0         # tesseract word confidence, 0-100
_TESS_CONFIG = "--psm 11"     # sparse text: anywhere on the page, no layout


def dimension_lines(lines: Sequence[Tuple[Box, str]]) -> List[Box]:
    out = []
    for box, text in lines:
        digits = [len(run) for run in _digit_runs(text)]
        if not digits or len(text) > _MAX_CHARS or max(digits) > _MAX_DIGIT_RUN:
            continue
        x0, y0, x1, y1 = box
        if not _MIN_H <= min(x1 - x0, y1 - y0) <= _MAX_H:
            continue
        out.append(tuple(box))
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


def _dedupe(items, key=lambda it: it, iou: float = 0.5):
    """First wins; later items overlapping a kept one past `iou` are dropped.
    Tiles and the two orientations find the same line more than once."""
    kept = []
    for it in items:
        if all(_iou(key(it), key(k)) < iou for k in kept):
            kept.append(it)
    return kept


def tesseract_lines(image: Image.Image) -> List[Tuple[Box, str]]:
    """Tesseract words grouped into its own lines (block, par, line)."""
    import pytesseract
    data = pytesseract.image_to_data(image, lang="deu+eng", config=_TESS_CONFIG,
                                     output_type=pytesseract.Output.DICT)
    lines: Dict[tuple, List[int]] = {}
    for i, text in enumerate(data["text"]):
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            continue
        if not str(text).strip() or conf < _TESS_MIN_CONF:
            continue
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
                    " ".join(str(data["text"][i]).strip() for i in idx)))
    return out


def _starts(n: int, tile: int, step: int) -> List[int]:
    if n <= tile:
        return [0]
    return list(range(0, n - tile, step)) + [n - tile]


def paddle_lines(image: Image.Image, backend, tile: int = 1600,
                 overlap: int = 200) -> List[Tuple[Box, str]]:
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
            for (x0, y0, x1, y1), text, _score in backend.detect_lines(crop):
                found.append(((x0 + tx, y0 + ty, x1 + tx, y1 + ty), text))
    return _dedupe(found, key=lambda it: it[0])


def propose(image: Image.Image, line_fn: Callable, existing: Sequence[Box]) -> List[Box]:
    """Dimension-shaped lines, read upright and rotated 90 degrees (a source
    may only recognise horizontal text), one box per line, none on top of a
    box the pipeline already has."""
    w = image.width
    boxes = dimension_lines(line_fn(image))
    boxes += [unrotate_box(b, w)
              for b in dimension_lines(line_fn(image.rotate(90, expand=True)))]
    return not_covered(_dedupe(boxes), existing)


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


def proposal_check(dumps, golds, scores, drawings: Dict[str, Path], params,
                   proposer: Callable, source: str) -> Dict:
    """Totals over every scored document. `proposer(image, existing_boxes)`
    returns proposal boxes in the image's pixels; `drawings` maps doc id to
    its original."""
    total: Dict = {"source": source, "docs": 0, "no_drawing": 0,
                   "scale_mismatch": 0, "page_mismatch": 0}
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
        c = count_doc(dump, gold, s, proposer(_mask(page), existing), params)
        total["docs"] += 1
        for k, v in c.items():
            total[k] = total.get(k, 0) + v
    total["isolated_covered_frac"] = _frac(total.get("isolated_covered", 0),
                                           total.get("isolated", 0))
    total["contended_covered_frac"] = _frac(total.get("contended_covered", 0),
                                            total.get("contended", 0))
    total["far_per_doc"] = _frac(total.get("far_from_gold", 0), total["docs"])
    return total
