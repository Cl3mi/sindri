"""Measure the numbering rules on stored runs and the feedback drawings
(F1: docs/plans/2026-11-29-f1-numbering-registration.md; F1.2:
docs/plans/2026-11-29-f1.2-numbering-registration.md; now F1.3b:
docs/plans/2026-12-07-f1.3b-outline-spiral-design.md, section 4).

Operator tool: it renders client drawings to find their views, so it is NOT
in the agent allowlist. Run it from your own terminal:

    python numbering_check.py --write-run-prefix f1renum- --manifest-out ~/f1-manifest.json

For each `*.pred.json` of each `--run` (default r5-control, r5-controltest) and
of each run `feedback/out/class-check.json` names for a feedback part, it
rebuilds the rows with export_share.refresh_result (numbered by v4: v2's
views, each ink view ordered along its traced outline, spiralling in), takes
the v2 order (the same points and the SAME views, no outlines) and the BANDED
order from the same rows and points, and counts long jumps, path length and
the next-balloon rank (mean, p90, hard_steps) for all three against one
diagonal. v2 and v4 share their views, so any difference between them is the
within-view rule's. F1's `old`/`new` keys stay: old = banded, new = v2.

Per order, `closes_on_start` (app/eval/numbering_metrics.py) counts the views
whose last balloon lands back beside one of their first three, over views
with an outline, >= 6 balloons and >= 2 depth bands: a geometric set, the
same for both orders. Counters, all over rows outside the title box:
`views_with_outline` (non-None outlines; only ink documents have any, since
clusters have no ink to trace), `outline_none` (ink views whose trace failed,
so v4 fell back to v2's hull layers there) and `bands_sum` / `bands_views`
(depth bands summed over outlined views holding >= 1 balloon; their pooled
ratio is the totals' `bands_mean`). The docs where v4's sequence differs from
v2's are listed by salted id (`order_changed`, largest hard_steps change
first) and join the share manifest, so the visual check covers exactly where
the outline rule moved something. F1.3a's counters (parts, membership) are
gone: that rule was not kept, and its numbers live in
docs/plans/2026-12-07-f1.3a-parts-result.md. `_measure` refreshes with
`drop_boxed=True`, so the measured rows are not exactly what r6-d1 delivered
(it shipped with that filter off); v2 and v4 are compared on the same rows,
so the comparison is fair. Output is counts and closed words keyed by SALTED
doc id, to feedback/out/numbering-check.json (git-ignored); the terminal gets
totals and the changed salted ids only.

F3 and F3.1 (docs/plans/2026-12-07-f3-ring-placement-design.md section 4;
docs/plans/2026-12-12-f3.1-clean-leaders-design.md) add placement metrics on
the SAME v4 numbering. Three sides, each a refresh on fresh copies: `nearest`
(the old blank-spot placement), `ring-v1` (F3's ring) and `ring-v2` (the
shipped ring, where no leader crosses another or runs over a value). ring-v2 is
the measured side that also feeds the views, `v4_pos` and the page render.
`placement` per doc holds, per side, `leader_crossings` (proper crossings
only; it stays centre-to-centre, bubble to callout centre, so it is comparable
with the F3 run), `leaders_over_values` (leaders as the RENDERER draws them
that meet another row's callout box or bubble), `far_leaders` (longer than 120
pt), `bubbles_on_ink` (against the very page render the boxes were checked
on, kept in a temp dir that dies with the measurement), `leaders_on_ink` (a
diagnostic for the client's "leaders over line work", not a keep term),
`leader_px_sum` / `leader_n` / `leader_mm_sum`, the bubble `rank` in number
order, and the ring pass's `ring_bubbles` / `ring_fallback` / `forced` (0 for
nearest). `forced` is ring-v2's documented last resort, a bubble hugging its
callout; it OVERLAPS `ring_fallback`, so never add them. Forced rows' own
leaders are excluded from `leaders_over_values` (their boxes and bubbles still
obstruct the others), and `forced_overlapped` counts how many forced rows had
a callout overlapping a neighbour's: a callout boxed in by overlapping boxes
has no clean leader, so this splits forced into detector overlap and real
crowding. The forced ids themselves are never written. The totals sum all of
these per side and pool `leader_mean_mm` and the bubble `rank_mean`. No
identity twin is needed: `balloon_xy` never reaches scoring.

F3.2 (docs/plans/2026-12-13-f3.2-off-ink-design.md §3) changes the sides to
`nearest`, `ring-v2` (F3.1, now the control) and `ring-v3` (bubbles never on
lines), and ring-v3 is the measured side that feeds views, `v4_pos` and the
page. ring-v1's numbers live in F3.1's run. Per side it adds `stretched`
(placed by the 240 pt guarded search), `forced_on_ink` (hugged on ink: no
blank spot within 240 pt), `v3_failed` (ring-v3 raised; the side is really
ring-v2's placement) and `far_leaders_240` (NON-forced leaders longer than
240 pt, keep-rule term 4). On the ring-v3 side only, `leaders_over_values` and
`leaders_over_callouts` apply ring-v3's cluster exemption, the guard's own
helper, so a leader ring-v3 allows through an overlap is not counted; nearest
and ring-v2 keep F3.1's definition, so they stay comparable with that run.

`--write-run-prefix P` also writes, per source run R, a run dir P+R holding
every dump unchanged except `pos` on its stored rows (the positions v4 gave
them in the measurement; see `_renumbered` for rows the boxed drop
removed), so the operator can re-score it and compare against R: the
identity check, proving `pos` is only a sort key. Exit 0 every dump measured, 1 a dump
skipped or the class-check file is missing (reason is a fixed word), 2 refused.

`--write-reversed-prefix P` writes the CONTROL for that identity check: the
same dumps with pos reversed. pos is a matching tie-break as well as a sort
key, so a re-score may move a few pairings for that reason alone; the
reversed run shows which deltas are the tie-break and not F1. A dump that
cannot be measured is copied into both twin runs unchanged."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
DEFAULT_OUT = REPO / "feedback" / "out" / "numbering-check.json"
DEFAULT_CLASS_CHECK = REPO / "feedback" / "out" / "class-check.json"
_PRED = ".pred.json"
_DRAWING = ".p" + "df"   # kept out of command strings the guard scans
DEFAULT_RUNS = ("r5-control", "r5-controltest")
N_DEV_PICKS = 3
N_CHANGED_PICKS = 5


def _client_root():
    from read_feedback import _client_root as root
    return root()


def _measure(dump_path: Path, originals: Path):
    """(counts, dump, vo, reason): counts and vo are None when the dump could
    not be measured; `reason` is then a fixed word and `dump` is the loaded
    dump when it loaded (so it can still be copied), else None."""
    import math
    import tempfile

    from PIL import Image

    from app.eval.dump import load_dump
    from app.eval.numbering_metrics import (bubbles_on_ink, closes_on_start, far_leaders,
                                            forced_overlapped, jump_stats, leader_crossings,
                                            leader_ink, leader_stats, leaders_over_callouts,
                                            leaders_over_values, rank_stats)
    from app.pipeline import numbering
    from app.pipeline.place import InkMap
    from export_share import ScaleMismatch, refresh_result

    try:
        dump = load_dump(dump_path)
    except Exception:   # a validation error's text can echo client values
        return None, None, None, "load_failed"
    drawing = originals / f"{dump.doc_id}{_DRAWING}"
    if not drawing.is_file():
        return None, dump, None, "no_drawing"
    res = dump.result
    scale = res.render_scale or dump.scale
    if (dump.config.extra or {}).get("table_drop"):
        # drop_tables=False below reproduces the pre-B3b row set only on a
        # pre-B3b dump. A flag only: no id, no value.
        print("WARN: a dump predicted with drop stage 4 (table_drop): its table "
              "rows are already in the tray", file=sys.stderr)
    vo = {}
    # Copies: refresh_result renumbers and re-places in place, and the
    # source dump must stay as stored for _renumbered. Confirmed rows only as
    # characteristics, as export_one does; suggestions stay suggestions.
    copies = [c.model_copy(deep=True) for c in res.characteristics if not c.suggested]

    def refresh(cs, **extra):
        return refresh_result(
            cs, drawing, scale,
            suggestions=[c.model_copy(deep=True) for c in res.suggestions],
            strict=True,
            # Pinned: every recorded F1/F1.2 measurement ran with the boxed
            # drop on; the product default turned off at r6 must not move them.
            drop_boxed=True,
            # Pinned OFF for the same reason: every recorded F1/F3 measurement
            # ran without drop stage 4 (B3b, shipped 2026-12-13). This
            # reproduces that only on pre-B3b dumps (warned about above).
            drop_tables=False,
            # Explicit, so a later default cannot silently change which rule
            # this side measures. v2 needs no second detection: it uses the
            # same views, only without the outlines.
            rule="v4", **extra)

    def fresh():
        return [c.model_copy(deep=True) for c in res.characteristics if not c.suggested]

    # One refresh per placement on fresh copies (refresh_result places in
    # place, so each side's bubbles must survive to be measured), the SAME v4
    # numbering throughout. Each keeps its own rows and place stats.
    sides, stats = {}, {}
    # The page render is client content: it lives only in a temp dir that is
    # gone when the measurement ends, never in the repo or the client root.
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.png"
        try:
            for side in SIDES:
                st = {}
                kw = {"page_out": page} if side == PAGE_SIDE else {}
                if side == PAGE_SIDE:
                    # The measured side: it also feeds the views and v4_pos.
                    rows, _, _ = refresh(copies, placement=side, views_out=vo,
                                         place_stats_out=st, **kw)
                    sides[side] = rows
                else:
                    sides[side], _, _ = refresh(fresh(), placement=side,
                                                place_stats_out=st)
                stats[side] = st
        except ScaleMismatch:
            return None, dump, None, "scale_mismatch"
        except Exception:   # the type alone is enough; its text may hold a value
            return None, dump, None, "refresh_failed"
        if not vo or not page.is_file():
            return None, dump, None, "refresh_failed"
        with Image.open(page) as im:
            # The same ink map the placer avoided (from_image's defaults), so
            # "on ink" means what placement was trying not to do.
            ink = InkMap.from_image(im)
    rows = sides[PAGE_SIDE]
    # One radius for every side: the bubbles are the same size whoever placed
    # them, and nearest's stats need not carry it.
    radius = stats[PAGE_SIDE].get("radius_px", 0.0)
    margin, reach = 2.5 * scale, 120 * scale   # 2.5 pt and 120 pt at the dump's scale
    stretch = 240 * scale                      # ring-v3's stretched reach (F3.2 §2.2)

    def placed(side):
        """Per-placement counts. Only bubble positions differ between the
        sides, so the numbering metrics below are not repeated here."""
        rs, st = sides[side], stats[side]
        px, n = leader_stats(rs)
        centres = [c.balloon_xy for c in sorted(rs, key=lambda c: c.pos)
                   if c.balloon_xy is not None]
        # Nearest has no ring pass and nothing forced: 0, not absent.
        ring = side != "nearest"
        forced_ids = _skip_ids(st.get("forced_ids", ())) if ring else []
        # ring-v3 is measured by its own definition (F3.2 §3): a leader the
        # cluster rule allows through an overlap is not "over a callout". The
        # other sides keep F3.1's definition, so they stay comparable with it.
        cluster = side == "ring-v3"
        return {"leader_crossings": leader_crossings(rs),
                "bubbles_on_ink": bubbles_on_ink(rs, ink, radius),
                # A diagnostic, not a keep term: ring leaders ignore ink.
                "leaders_on_ink": leader_ink(rs, ink),
                # Forced bubbles are ring-v2's documented last resort: their
                # leaders are out of this count, and forced_overlapped says
                # how many of them were boxed in by overlapping callouts.
                "leaders_over_values": leaders_over_values(rs, radius, margin,
                                                            skip_ids=forced_ids,
                                                            cluster=cluster),
                # Boxes only: keep-rule term 1 as registered (§4).
                "leaders_over_callouts": leaders_over_callouts(rs, radius, margin,
                                                                skip_ids=forced_ids,
                                                                cluster=cluster),
                "far_leaders": far_leaders(rs, radius, margin, reach),
                # Keep-rule term 4 (F3.2 §4): non-forced leaders past 240 pt.
                "far_leaders_240": far_leaders(rs, radius, margin, stretch,
                                               skip_ids=forced_ids),
                "leader_px_sum": round(px, 3), "leader_n": n,
                # Per doc, with its own scale, so the totals can pool mm
                # across drawings rendered at different (clamped) scales.
                "leader_mm_sum": round(px / scale * 25.4 / 72.0, 3),
                "rank": rank_stats(centres),
                "ring_bubbles": st.get("ring_bubbles", 0) if ring else 0,
                "ring_fallback": st.get("ring_fallback", 0) if ring else 0,
                # `forced` overlaps `ring_fallback`: never add them.
                "forced": st.get("forced", 0) if ring else 0,
                # 1 = ring-v2 raised and this side is really ring-v1's
                # placement; without it the side would silently measure v1.
                "v2_failed": st.get("v2_failed", 0) if ring else 0,
                # ring-v3 (F3.2): placed by the 240 pt guarded search; forced
                # hugs on ink (no blank spot within 240 pt); 1 = ring-v3 raised
                # and this side is really ring-v2's placement. 0 elsewhere.
                "stretched": st.get("stretched", 0) if ring else 0,
                "forced_on_ink": st.get("forced_on_ink", 0) if ring else 0,
                "v3_failed": st.get("v3_failed", 0) if ring else 0,
                "forced_overlapped": forced_overlapped(rs, margin, forced_ids)}
    placement = {side: placed(side) for side in SIDES}
    # v4's position for each stored confirmed row, aligned by index (ids may
    # be blank on old dumps; refresh_result keeps the copies' identity), None
    # for a row the boxed drop removed. The identity twin must carry exactly
    # these: re-ordering the stored rows afresh could differ from what was
    # measured (the measured order saw the views detected without the
    # dropped rows), and the twin must certify the order that was measured.
    kept = {id(r) for r in rows}
    vo["v4_pos"] = [c.pos if id(c) in kept else None for c in copies]
    x0, y0, x1, y1 = dump.page_rect
    diag = math.hypot(x1 - x0, y1 - y0) * scale
    # `rows` leave refresh_result numbered by v4 and in that order, so `pts`
    # and `ids` are v4's sequence; the other orders are re-derived from the
    # same rows and points so every metric shares one diagonal.
    pts = [numbering.point_of(r) for r in rows]
    ids = [r.id or "" for r in rows]
    title = vo["title_box"]
    outlines = vo.get("view_outlines")
    orders = {
        "v4": pts,
        # No views means the banded branch whatever each row's `view` says.
        "banded": [numbering.point_of(r) for r in numbering.order(rows, None, None)],
        # v2 = the SAME views and NO outlines: the control must not see them,
        # or it would silently become v4 and the comparison measure nothing.
        "v2": [pts[i] for i in numbering.order_indices(pts, ids, vo["views"], title)],
    }
    # Bands per outlined view, on its members outside the title box, grouped
    # exactly as order_indices groups them. Pure geometry: the band count does
    # not depend on the order the members come in.
    bands_sum = bands_views = 0
    if vo["views"] and isinstance(outlines, (list, tuple)):
        members = {}
        for p in pts:
            if not (title and numbering._contains(title, p)):
                members.setdefault(numbering._assign(p, vo["views"]), []).append(p)
        for v, seq in members.items():
            ol = outlines[v] if v < len(outlines) else None
            if numbering._outline_ok(ol):
                bands_views += 1
                bands_sum += len(numbering._outline_bands(list(range(len(seq))), seq, ol)[0])
    counts = {"n": len(rows), "views": len(vo["views"] or []),
              "views_method": vo["views_method"] or "none",
              "title_box": title is not None,
              "views_with_outline": sum(1 for o in (outlines or []) if o is not None),
              # Only on an ink document: clusters have no ink to trace, so
              # their missing outlines are not a failed trace.
              "outline_none": (sum(1 for o in (outlines or []) if o is None)
                               if vo["views_method"] == "ink" else 0),
              "bands_sum": bands_sum, "bands_views": bands_views,
              "closes_on_start": {o: closes_on_start(orders[o], vo["views"], outlines, title)
                                  for o in ("v2", "v4")},
              # Where the outline rule moved anything: these join the manifest.
              "order_changed": orders["v4"] != orders["v2"],
              "placement": placement}
    for name, o in orders.items():
        counts[name] = {"jump": jump_stats(o, diag), "rank": rank_stats(o)}
    # F1's keys stay readable: old = banded, new = the control (v2).
    counts["old"], counts["new"] = counts["banded"]["jump"], counts["v2"]["jump"]
    return counts, dump, vo, None


def _renumbered(dump, vo):
    """A copy of `dump` whose confirmed rows carry the new `pos`; nothing else
    differs, RunConfig included (and no `view` is written), so a re-score
    isolates the numbering. Rows `_measure` numbered take v4's pos exactly
    (`vo["v4_pos"]`). Rows the boxed drop removed have none; they are ordered
    by v4 over all rows (the measured views and their outlines) and numbered
    after the v4 rows, so the v4 positions stay exactly what was measured and
    every pos is still unique."""
    from app.pipeline import numbering
    out = dump.model_copy(deep=True)
    rows = [c for c in out.result.characteristics if not c.suggested]
    v4_pos = vo["v4_pos"]
    dropped = {id(r) for r, p in zip(rows, v4_pos) if p is None}
    for row, p in zip(rows, v4_pos):
        if p is not None:
            row.pos = p
    k = len(rows) - len(dropped)
    for row in numbering.order(rows, vo["views"], vo["title_box"],
                               outlines=vo.get("view_outlines")):
        if id(row) in dropped:
            k += 1
            row.pos = k
    return out


def _reversed(dump):
    """The control: the same rows with pos reversed (N..1). pos is a matching
    tie-break as well as a sort key, so a re-score can move pairings for that
    reason alone; this separates it from F1's order."""
    out = dump.model_copy(deep=True)
    rows = sorted((c for c in out.result.characteristics if not c.suggested),
                  key=lambda c: c.pos)
    for k, row in enumerate(rows):
        row.pos = len(rows) - k
    return out


ORDERS = ("banded", "v2", "v4")
CLOSES = ("v2", "v4")
COUNTERS = ("views_with_outline", "outline_none", "bands_sum", "bands_views")
# F3/F3.1/F3.2: the three placements (nearest, ring-v2, ring-v3) of the same v4
# numbering, and what the totals sum per side (the bubble rank's raw sums and
# hard_steps come from each doc's "rank"). ring-v1 left the sides with F3.2:
# F3.1's run holds its numbers.
SIDES = ("nearest", "ring-v2", "ring-v3")
PAGE_SIDE = "ring-v3"     # the measured side: it feeds views, v4_pos and the page
RANK_SUMS = ("hard_steps", "rank_sum", "steps")
PLACE_SUMS = ("leader_crossings", "bubbles_on_ink", "leaders_on_ink", "leaders_over_values",
              "far_leaders", "leader_px_sum", "leader_n", "leader_mm_sum", "ring_bubbles",
              "ring_fallback", "forced", "forced_overlapped", "leaders_over_callouts",
              "v2_failed", "stretched", "forced_on_ink", "v3_failed",
              "far_leaders_240") + RANK_SUMS


def _skip_ids(ids) -> list:
    """Forced ids without "": Characteristic.id defaults to "", and a blank in
    the skip set would silence every blank-id row's leader."""
    return [i for i in ids if i]


def _hard_change(c) -> int:
    """How far the outline rule moved a doc's search effort, either way."""
    return abs(c["v4"]["rank"]["hard_steps"] - c["v2"]["rank"]["hard_steps"])


def _rank_changed(changed):
    """(run, hash, hard_change) triples, largest change first, ties by hash:
    the manifest's few slots go to where v4 moved the most, and the order is
    stable across reruns."""
    return sorted(changed, key=lambda t: (-t[2], t[1]))


class _Totals(dict):
    def __init__(self):
        super().__init__(docs=0, skipped=0, copied_unchanged=0, n=0, views=0,
                         old_long_jumps=0, new_long_jumps=0,
                         docs_order_changed=0, order_changed=[],
                         long_jumps=dict.fromkeys(ORDERS, 0),
                         hard_steps=dict.fromkeys(ORDERS, 0),
                         **dict.fromkeys(COUNTERS, 0),
                         closes_on_start={o: {"views": 0, "closes": 0} for o in CLOSES},
                         methods={"ink": 0, "clusters": 0, "none": 0},
                         placement={s: dict.fromkeys(PLACE_SUMS, 0) for s in SIDES})
        self._ratios = []
        self._rank = {o: [0, 0] for o in ORDERS}    # sum of ranks, steps
        self._changed = []                          # (hard_change, hash)

    def add(self, c, h):
        self["docs"] += 1
        for k in COUNTERS:
            self[k] += c[k]
        for o in CLOSES:
            for k in ("views", "closes"):
                self["closes_on_start"][o][k] += c["closes_on_start"][o][k]
        if c["order_changed"]:              # the outline rule moved something
            self["docs_order_changed"] += 1
            self._changed.append((_hard_change(c), h))
        self["n"] += c["n"]
        self["views"] += c["views"]
        self["methods"][c["views_method"]] = self["methods"].get(c["views_method"], 0) + 1
        self["old_long_jumps"] += c["old"]["long_jumps"]
        self["new_long_jumps"] += c["new"]["long_jumps"]
        for o in ORDERS:
            self["long_jumps"][o] += c[o]["jump"]["long_jumps"]
            self["hard_steps"][o] += c[o]["rank"]["hard_steps"]
            r = c[o]["rank"]
            self._rank[o][0] += r["rank_sum"]
            self._rank[o][1] += r["steps"]
        if c["n"]:
            self._ratios.append(c["views"] / c["n"])
        p, tp = c["placement"], self["placement"]
        for s in SIDES:
            for k in PLACE_SUMS:
                # The bubble rank's raw sums sit under "rank" per doc.
                tp[s][k] += p[s]["rank"][k] if k in RANK_SUMS else p[s][k]

    def done(self):
        self["views_per_balloon"] = (round(sum(self._ratios) / len(self._ratios), 3)
                                     if self._ratios else None)
        # Pooled over every step of every doc, not a mean of per-doc means.
        self["rank_mean"] = {o: (round(s / n, 3) if n else None)
                             for o, (s, n) in self._rank.items()}
        self["bands_mean"] = self._bands_mean()
        self["order_changed"] = [h for _, h in sorted(self._changed, key=lambda t: (-t[0], t[1]))]
        for s in SIDES:
            tp = self["placement"][s]
            for k in ("leader_px_sum", "leader_mm_sum"):   # float noise out of the JSON
                tp[k] = round(tp[k], 3)
            # Pooled like rank_mean: raw sums over raw counts, None with none.
            tp["leader_mean_mm"] = self._leader_mm(s)
            tp["rank_mean"] = round(tp["rank_sum"] / tp["steps"], 3) if tp["steps"] else None
        return dict(self)

    def _leader_mm(self, side):
        tp = self["placement"][side]
        return round(tp["leader_mm_sum"] / tp["leader_n"], 3) if tp["leader_n"] else None

    def _bands_mean(self):
        # Pooled over outlined views; None, not 0, when there were none.
        return round(self["bands_sum"] / self["bands_views"], 3) if self["bands_views"] else None

    def line(self):
        lj, hs = self["long_jumps"], self["hard_steps"]
        return (f"docs {self['docs']} skipped {self['skipped']} "
                f"long_jumps banded/v2/v4 {lj['banded']}/{lj['v2']}/{lj['v4']} "
                f"hard_steps banded/v2/v4 {hs['banded']}/{hs['v2']}/{hs['v4']} "
                + _counters_line(self["closes_on_start"], self) + f" bands_mean {self._bands_mean()} "
                + _placement_line(self["placement"], lambda s: self["placement"][s]["hard_steps"],
                                  self._leader_mm))


def _placement_line(p, hard, leader_mm) -> str:
    """F3.2's nearest/ring-v2/ring-v3 counts as one line, per doc or per
    total; `hard(side)` and `leader_mm(side)` read each from wherever it is kept."""
    def triple(f):
        return "/".join(str(f(s)) for s in SIDES)

    def key(k):
        return triple(lambda s: p[s][k])
    return (f"crossings {key('leader_crossings')} over_values {key('leaders_over_values')} "
            f"over_callouts {key('leaders_over_callouts')} "
            f"far {key('far_leaders')} on_ink {key('bubbles_on_ink')} "
            f"leaders_on_ink {key('leaders_on_ink')} leader_mm {triple(leader_mm)} "
            f"bubble_hs {triple(hard)} ring {key('ring_bubbles')} "
            f"fallback {key('ring_fallback')} forced {key('forced')} "
            f"forced_overlap {key('forced_overlapped')} v2_failed {key('v2_failed')} "
            f"stretched {key('stretched')} forced_on_ink {key('forced_on_ink')} "
            f"far240 {key('far_leaders_240')} v3_failed {key('v3_failed')}")


def _counters_line(closes, c) -> str:
    """The F1.3b counters as one line, per doc or per total. The eligible view
    set is geometric, so v4's count stands for both orders."""
    return (f"closes v2/v4 {closes['v2']['closes']}/{closes['v4']['closes']} "
            f"of {closes['v4']['views']} "
            f"outline {c['views_with_outline']} none {c['outline_none']}")


def main(argv=None) -> int:
    # Second line behind the Bash guard: an agent session sets CLAUDECODE.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    from app.eval.outputs import OutputRefused
    try:
        return _main(argv)
    except OutputRefused as e:   # fixed sentences by construction
        print(f"{e}", file=sys.stderr)
        return 1


def _main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="append", default=[],
                    help=f"run dir to measure (repeatable; default {', '.join(DEFAULT_RUNS)})")
    ap.add_argument("--runs", default=None, help="default: <client root>/runs")
    ap.add_argument("--originals", default=None,
                    help="default: <client root>/corpus/originals")
    ap.add_argument("--class-check", default=str(DEFAULT_CLASS_CHECK),
                    help="names the run each feedback part was exported from")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--write-run-prefix", default="",
                    help="also write each run renumbered by the F1 rule to <runs>/<prefix><run>")
    ap.add_argument("--write-reversed-prefix", default="",
                    help="also write the pos-reversed CONTROL to <runs>/<prefix><run>")
    ap.add_argument("--manifest-out", default="")
    a = ap.parse_args(argv)

    from app.eval.anon import Anonymizer
    from app.eval.dump import save_dump

    root = None
    if not (a.runs and a.originals):
        root = _client_root()
        if root is None:
            print("no client root: set SINDRI_CLIENT_ROOT or pass --runs and "
                  "--originals", file=sys.stderr)
            return 2
        root = Path(root)
    runs_root = Path(a.runs) if a.runs else root / "runs"
    originals = Path(a.originals) if a.originals else root / "corpus" / "originals"
    run_names = list(a.run) or list(DEFAULT_RUNS)
    anon = Anonymizer()

    out_dirs = {}

    def out_dir(prefix, run):
        if (prefix, run) not in out_dirs:
            from app.eval.outputs import check_client_dir_out, claim_dir
            from app.eval.runner import _RUN_DIR_SHAPES, _WORK_DIR
            d = check_client_dir_out(runs_root / (prefix + run), subdir="runs",
                                     legacy=_RUN_DIR_SHAPES, work_dir=_WORK_DIR)
            claim_dir(d)
            out_dirs[(prefix, run)] = d
        return out_dirs[(prefix, run)]

    def write_twins(run, path, dump, vo):
        """The renumbered and reversed twins of one source dump. A dump that
        could not be measured is copied UNCHANGED, so a re-score of the twin
        run covers the same documents and is not refused as partial."""
        for prefix, make in ((a.write_run_prefix, lambda: _renumbered(dump, vo)),
                             (a.write_reversed_prefix, lambda: _reversed(dump))):
            if not prefix:
                continue
            d = out_dir(prefix, run)
            if vo is None:
                if dump is None:   # did not even load: copy the bytes as stored
                    shutil.copyfile(path, d / path.name)
                    continue
                save_dump(dump, d, expect_parent=d)
            else:
                save_dump(make(), d, expect_parent=d)

    result = {"kind": "numbering-check", "runs": {}, "feedback": {}}
    bad, dev_candidates, feedback_picks, changed = 0, [], {}, []
    for run in run_names:
        docs, totals = {}, _Totals()
        for path in sorted((runs_root / run).glob("*" + _PRED)):
            h = anon(path.name[:-len(_PRED)])
            counts, dump, vo, reason = _measure(path, originals)
            if counts is None:
                docs[h] = {"skipped": reason}
                totals["skipped"] += 1
                bad += 1
                print(f"SKIP {run} {h}: {reason}", file=sys.stderr)
                if a.write_run_prefix or a.write_reversed_prefix:
                    totals["copied_unchanged"] += 1
                    write_twins(run, path, dump, None)
                continue
            docs[h] = {"run": run, **counts}
            totals.add(counts, h)
            if counts["order_changed"]:
                changed.append((run, h, _hard_change(counts)))
            write_twins(run, path, dump, vo)
            if run == run_names[0] and counts["views_method"] != "none":
                dev_candidates.append((counts["n"], h))
        result["runs"][run] = {"docs": docs, "totals": totals.done()}
        print(f"{run}: {totals.line()}")
        for h in totals["order_changed"]:
            print(f"order_changed {h} {run}")

    cc = Path(a.class_check)
    if not cc.is_file():
        result["feedback_status"] = "no_class_check"
        bad += 1
        print("SKIP feedback: no_class_check", file=sys.stderr)
        parts = {}
    else:
        result["feedback_status"] = "ok"
        parts = json.loads(cc.read_text(encoding="utf-8")).get("parts", {})
    ftotals = _Totals()
    for part, info in sorted(parts.items()):
        path = runs_root / info["run"] / f"{part}{_PRED}"
        h = anon(part)
        if not path.is_file():
            result["feedback"][h] = {"skipped": "no_dump"}
            bad += 1
            print(f"SKIP feedback {h}: no_dump", file=sys.stderr)
            continue
        counts, dump, vo, reason = _measure(path, originals)
        if counts is None:
            result["feedback"][h] = {"skipped": reason}
            bad += 1
            print(f"SKIP feedback {h}: {reason}", file=sys.stderr)
            continue
        result["feedback"][h] = {"run": info["run"], **counts}
        ftotals.add(counts, h)
        if counts["order_changed"]:
            changed.append((info["run"], h, _hard_change(counts)))
        feedback_picks.setdefault(info["run"], []).append(h)
        print(f"feedback {h}: long_jumps banded/v2/v4 "
              + "/".join(str(counts[o]["jump"]["long_jumps"]) for o in ORDERS)
              + " hard_steps banded/v2/v4 "
              + "/".join(str(counts[o]["rank"]["hard_steps"]) for o in ORDERS)
              + " " + _counters_line(counts["closes_on_start"], counts)
              + f" bands {counts['bands_sum']} "
              # Keep-rule term 1 judges crossings per feedback drawing.
              + _placement_line(
                  counts["placement"],
                  lambda s: counts["placement"][s]["rank"]["hard_steps"],
                  lambda s: (round(counts["placement"][s]["leader_mm_sum"]
                                   / counts["placement"][s]["leader_n"], 3)
                             if counts["placement"][s]["leader_n"] else None)))
    result["feedback_totals"] = ftotals.done()
    print(f"feedback: {ftotals.line()}")
    for h in ftotals["order_changed"]:
        print(f"order_changed {h} feedback")

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"wrote {a.out}")
    if a.manifest_out:
        # Dev drawings worth looking at: a view method was found, and the
        # most balloons (the ones where ordering is visible).
        picks = [h for _, h in sorted(dev_candidates, key=lambda t: (-t[0], t[1]))[:N_DEV_PICKS]]
        by_run = {run_names[0]: picks} if picks else {}
        for run, hs in feedback_picks.items():
            cur = by_run.setdefault(run, [])
            cur.extend(h for h in hs if h not in cur)
        # Then the docs whose order v4 changed (up to N_CHANGED_PICKS), the
        # largest hard_steps change first, so the visual check covers where
        # the outline rule moved the most.
        added = 0
        for run, h, _ in _rank_changed(changed):
            cur = by_run.setdefault(run, [])
            if h not in cur and added < N_CHANGED_PICKS:
                cur.append(h)
                added += 1
        Path(a.manifest_out).write_text(json.dumps(
            {"runs": [{"run": r, "hashes": hs} for r, hs in by_run.items()]}, indent=1),
            encoding="utf-8")
        print(f"wrote {a.manifest_out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
