"""Detect inspection characteristics on a bare (un-ballooned) drawing.

Stage 1 of the pipeline: tile the rendered page, run the VLM as a detector on
each tile, map tile-local boxes back to page space, then merge and dedupe.
"""
import json
import os
import statistics
import sys
from dataclasses import dataclass

# Detection tiling defaults. Smaller tiles zoom the detector in on each callout,
# giving more precise localization and catching small marks the model skips on a
# coarse tile; the cost is more VLM calls (slower). Overridable per-run with the
# VLM_TILE / VLM_TILE_OVERLAP env vars without a code change.
_DEFAULT_TILE = 1024
_DEFAULT_OVERLAP = 0.15

# merge_adjacent's stacking knobs, env-overridable for the same reason as the
# tiling ones: an experiment arm on the GPU host should be an env change, not a
# rebuild. max_lines=1 disables stacking merges entirely, which is the sharpest
# available test of whether merging is what strands a second gold balloon.
_DEFAULT_X_TOL = 20
_DEFAULT_Y_GAP = 20
_DEFAULT_MAX_LINES = 2


def _resolve_tiling(tile, overlap, env=None):
    """Resolve (tile, overlap): explicit args win, then env (VLM_TILE /
    VLM_TILE_OVERLAP), then the smaller built-in defaults. Malformed env values
    are ignored rather than fatal."""
    env = os.environ if env is None else env
    if tile is None:
        try:
            tile = int(env["VLM_TILE"])
        except (KeyError, ValueError, TypeError):
            tile = _DEFAULT_TILE
    if overlap is None:
        try:
            overlap = float(env["VLM_TILE_OVERLAP"])
        except (KeyError, ValueError, TypeError):
            overlap = _DEFAULT_OVERLAP
    return tile, overlap


def _resolve_merge(x_tol=None, y_gap=None, max_lines=None, env=None):
    """Resolve merge_adjacent's knobs: explicit args, then env, then defaults.
    Malformed env values are ignored rather than fatal, matching _resolve_tiling
    — a typo in an experiment arm must not silently become a different run."""
    env = os.environ if env is None else env

    def pick(name, given, default):
        if given is not None:
            return given
        try:
            return int(env[name])
        except (KeyError, ValueError, TypeError):
            return default

    return (pick("SINDRI_MERGE_X_TOL", x_tol, _DEFAULT_X_TOL),
            pick("SINDRI_MERGE_Y_GAP", y_gap, _DEFAULT_Y_GAP),
            pick("SINDRI_MERGE_MAX_LINES", max_lines, _DEFAULT_MAX_LINES))


def active_knobs(env=None) -> dict:
    """Every detection knob actually in effect, for RunConfig.extra.

    Without this two experiment arms produce reports that cannot be told apart,
    and `_reusable_dump` — which compares the whole RunConfig — would treat a
    knob change as 'already predicted' and skip the document. The container's
    git_sha is always "unknown" (.git is dockerignored), so these values are the
    only thing distinguishing one arm's dumps from another's."""
    tile, overlap = _resolve_tiling(None, None, env=env)
    x_tol, y_gap, max_lines = _resolve_merge(env=env)
    return {"tile": tile, "tile_overlap": overlap, "merge_x_tol": x_tol,
            "merge_y_gap": y_gap, "merge_max_lines": max_lines}

from app.pipeline.geom import _iou, _x_aligned, _y_close, _union


@dataclass
class Detection:
    box: tuple        # (x0, y0, x1, y1) page-space pixels
    kind: str         # dimension|gdt|surface|note|material|theoretical
    conf: float
    inner_box: tuple = None     # frame-stripped read crop (boxed callouts only)
    cells: int = 1              # cell count for multi-cell GD&T frames
    subtype: str = None         # gdt|theoretical|note_ref (boxed callouts only)


def _starts(length: int, tile: int, step: int):
    if length <= tile:
        return [0]
    starts = list(range(0, length - tile + 1, step))
    if starts[-1] != length - tile:
        starts.append(length - tile)
    return starts


def tile_grid(width: int, height: int, tile: int = 1280, overlap: float = 0.15):
    """Overlapping tile boxes covering the page; last tile in each axis is
    flush to the far edge so nothing is dropped."""
    step = max(1, int(tile * (1 - overlap)))
    boxes = []
    for y0 in _starts(height, tile, step):
        for x0 in _starts(width, tile, step):
            boxes.append((x0, y0, min(x0 + tile, width), min(y0 + tile, height)))
    return boxes


def dedupe(detections, iou_thresh: float = 0.5):
    """Greedy NMS: keep the highest-confidence box, suppress later boxes of the
    SAME kind that overlap it past the threshold. Different kinds never suppress
    each other (a diameter and a GD&T frame may legitimately overlap)."""
    kept = []
    for d in sorted(detections, key=lambda d: -d.conf):
        if all(d.kind != k.kind or _iou(d.box, k.box) < iou_thresh for k in kept):
            kept.append(d)
    return kept


def resolve_cross_kind_overlaps(detections, iou_thresh: float = 0.7):
    """Suppress duplicate detections of the *same physical callout* that survived
    same-kind `dedupe` because they were classified as different kinds (e.g. one
    tile read a value as a `dimension`, an overlapping tile read it as a `gdt`
    frame). Keep the highest-confidence box; drop any other box — of any kind —
    overlapping it past a HIGH threshold. The threshold is deliberately stricter
    than `dedupe`'s so genuinely distinct callouts that merely touch (a diameter
    beside a GD&T frame) are preserved."""
    kept = []
    for d in sorted(detections, key=lambda d: -d.conf):
        if all(_iou(d.box, k.box) < iou_thresh for k in kept):
            kept.append(d)
    return kept


def merge_adjacent(detections, x_tol: int = 20, y_gap: int = 20, max_lines: int = 2):
    """Merge same-kind boxes that are horizontally aligned and vertically close,
    so a stacked callout (tolerance over a nominal) becomes one crop. Repeats
    until no further merge is possible.

    A merge is rejected if the resulting box would be taller than `max_lines`
    typical rows (median detection height + gaps). This stops a column of
    distinct stacked dimensions (e.g. Ø20 / Ø15 / Ø7) from collapsing into a
    single detection."""
    items = list(detections)
    if not items:
        return []
    line_h = statistics.median(b.box[3] - b.box[1] for b in items)
    cap = max_lines * line_h + (max_lines - 1) * y_gap
    changed = True
    while changed:
        changed = False
        out = []
        used = [False] * len(items)
        for i in range(len(items)):
            if used[i]:
                continue
            a = items[i]
            for j in range(i + 1, len(items)):
                if used[j]:
                    continue
                b = items[j]
                if (a.kind == b.kind and _x_aligned(a.box, b.box, x_tol)
                        and _y_close(a.box, b.box, y_gap)):
                    u = _union(a.box, b.box)
                    if (u[3] - u[1]) > cap:
                        continue
                    a = Detection(box=u, kind=a.kind, conf=max(a.conf, b.conf))
                    used[j] = True
                    changed = True
            out.append(a)
        items = out
    return items


_KINDS = {"dimension", "gdt", "surface", "note", "material", "theoretical"}


def _detection_from_item(it):
    """One validated Detection, or None for an item with no usable box. Shared by
    the whole-array path and the salvage path so both judge an item identically."""
    try:
        b = it["box"]
        box = (int(b[0]), int(b[1]), int(b[2]), int(b[3]))
        if box[2] <= box[0] or box[3] <= box[1]:
            return None
        kind = it.get("kind", "dimension")
        if kind not in _KINDS:
            kind = "dimension"
        conf = float(it.get("conf", 1.0))
        return Detection(box=box, kind=kind, conf=conf)
    except Exception:
        return None


def _salvage_items(raw: str, start: int):
    """Complete leading items of an array that was cut off. The generation cap
    ends a dense tile's list mid-item, and slicing to `rfind("]")` then either
    finds no bracket or one inside an item's own box, so the old parser threw the
    whole tile away. raw_decode takes items one at a time and stops at the first
    that does not parse, which is exactly the cut."""
    dec = json.JSONDecoder()
    i, n, items = start + 1, len(raw), []
    while i < n:
        while i < n and (raw[i].isspace() or raw[i] == ","):
            i += 1
        if i >= n or raw[i] == "]":
            break
        try:
            obj, i = dec.raw_decode(raw, i)
        except ValueError:
            break
        items.append(obj)
    return items


def parse_detections_status(raw: str):
    """Parse the VLM's detection output defensively; never raises.

    Returns (detections, status): "ok" (the array parsed whole), "salvaged"
    (cut off; the complete leading items were kept), "empty" (no array at all) or
    "failed" (an array opened but nothing in it was recoverable). The status is
    what lets a run count how many tiles lost items to the token cap."""
    if not raw:
        return [], "empty"
    start, end = raw.find("["), raw.rfind("]")
    if start == -1:
        return [], "empty"
    data, status = None, "ok"
    if end > start:
        try:
            data = json.loads(raw[start:end + 1])
        except Exception:
            data = None
    if not isinstance(data, list):
        data = _salvage_items(raw, start)
        status = "salvaged" if data else "failed"
    out = [d for d in (_detection_from_item(it) for it in data) if d is not None]
    return out, status


def parse_detections(raw: str):
    """Detections only; see parse_detections_status. A truncated list now yields
    its complete items instead of []."""
    return parse_detections_status(raw)[0]


# CV box sub-type -> detector kind. note_ref folds into the existing notes path.
_BOX_KIND = {"gdt": "gdt", "theoretical": "theoretical", "note_ref": "note"}


def _box_to_detection(b):
    return Detection(box=b.outer_box, kind=_BOX_KIND[b.subtype], conf=b.conf,
                     inner_box=b.inner_box, cells=b.cells, subtype=b.subtype)


def merge_boxes(vlm_dets, box_dets, iou_thresh: float = 0.5):
    """Intersection hybrid: a CV box is kept ONLY where it overlaps a VLM-detected
    callout — CV supplies the clean frame-stripped crop + cell structure for a box
    the VLM already identified, and suppresses that overlapped VLM detection. CV
    boxes with no VLM overlap are dropped (standalone CV over-detects structural
    rectangles like table cells). VLM detections not covered by a kept CV box are
    returned as-is."""
    converted = [_box_to_detection(b) for b in box_dets]
    kept_cv = [c for c in converted
               if any(_iou(c.box, v.box) > iou_thresh for v in vlm_dets)]
    kept_vlm = [v for v in vlm_dets
                if all(_iou(v.box, c.box) <= iou_thresh for c in kept_cv)]
    return kept_vlm + kept_cv


def detect_characteristics(image, backend, tile: int = None, overlap: float = None,
                           stats: dict = None):
    """Run the detector over overlapping tiles, map detections to page space,
    then merge stacked callouts and dedupe overlaps. A tile whose detection call
    fails is logged and skipped — never fatal. Tile size/overlap default to the
    smaller grid (env-overridable via VLM_TILE / VLM_TILE_OVERLAP).

    `stats`, when given, is filled with per-tile parse outcomes (tiles, ok,
    salvaged, failed, empty, unknown). A backend that does not report
    `last_detect_status` (tesseract, stubs) counts as "unknown", never as a
    healthy tile."""
    tile, overlap = _resolve_tiling(tile, overlap)
    width, height = image.size
    acc = []
    if stats is not None:
        stats.update(tiles=0, ok=0, salvaged=0, failed=0, empty=0, unknown=0)
    for (tx0, ty0, tx1, ty1) in tile_grid(width, height, tile, overlap):
        tile_img = image.crop((tx0, ty0, tx1, ty1))
        if stats is not None:
            stats["tiles"] += 1
        try:
            dets = backend.detect_regions(tile_img)
        except Exception as e:
            print(f"[sindri.detect] tile ({tx0},{ty0}) failed: {e!r}",
                  file=sys.stderr, flush=True)
            if stats is not None:
                stats["failed"] += 1
            continue
        if stats is not None:
            st = getattr(backend, "last_detect_status", None)
            stats[st if st in ("ok", "salvaged", "failed", "empty") else "unknown"] += 1
        for d in dets:
            acc.append(Detection(
                box=(d.box[0] + tx0, d.box[1] + ty0, d.box[2] + tx0, d.box[3] + ty0),
                kind=d.kind, conf=d.conf))
    from app.pipeline.boxes import detect_boxes
    x_tol, y_gap, max_lines = _resolve_merge()
    vlm = dedupe(merge_adjacent(acc, x_tol=x_tol, y_gap=y_gap,
                                max_lines=max_lines))
    merged = merge_boxes(vlm, detect_boxes(image))
    return resolve_cross_kind_overlaps(merged)
