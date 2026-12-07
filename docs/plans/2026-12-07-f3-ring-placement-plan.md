# F3 — bubbles on a ring around each part: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Placement rule `ring-v1`. For each view with a stored outline, the outer-band balloons' bubbles sit just outside the outline, spread along it in number order. A blocked spot is nudged outward; failing that, the bubble falls back to today's nearest-blank search, and the fallback is counted. Everything else is placed as today. `numbering_check` compares nearest and ring placement on the same v4 numbering.

**Architecture:**
- **`app/pipeline/ring.py` (new, pure):** order-preserving spacing (isotonic regression), arc positions and outward normals along an outline polygon, and `ring_targets`.
- **`place.place_balloons`:** gains `views`, `title_box`, `outlines`, `placement` and `stats`. When given views and outlines with `placement="ring"`, it runs a ring pass first, then today's loop for every row the ring did not place.
- **Callers:** `extract` and `export_share.refresh_result` pass what they already number with.
- **No JS:** the review UI never re-places bubbles.

**Tech Stack:** Python 3 / numpy / Pillow, pytest.

Design and registration: `docs/plans/2026-12-07-f3-ring-placement-design.md` (committed before this plan; §5 is the binding keep rule).

**Conventions (CLAUDE.md §4):**
- strict TDD, one task one commit, docstrings say WHY;
- never-fatal pipeline code;
- with no views or outlines, placement is byte-for-byte today's.

Run tests with `.venv/bin/python -m pytest -q -p no:cacheprovider <files>`. The full suite:
`env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost .venv/bin/python -m pytest -q -p no:cacheprovider --ignore=tests/browser --ignore=tests/test_vlm_verify_region.py --deselect tests/test_campaign_ops_smoke.py::test_local_up_serves_the_campaign_and_local_pull_packs_the_review`.
Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

---

### Task 1: ring geometry (`app/pipeline/ring.py`)

**Files:**
- Create: `app/pipeline/ring.py`
- Test: `tests/test_ring.py` (create)

- [ ] **Step 1: Failing tests** (`tests/test_ring.py`)

```python
import pytest

from app.pipeline.ring import point_at, ring_targets, space_in_order

SQUARE = [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]


def test_spacing_keeps_order_and_moves_as_little_as_possible():
    """F3: bubbles crowd where callouts bunch; spreading them must never swap
    two (that is what crossed the client's leaders) and should move each as
    little as possible (least squares, so leaders stay short)."""
    x = space_in_order([0, 5, 6, 30], 10)
    assert x == pytest.approx([-19 / 3, 11 / 3, 41 / 3, 30])
    assert all(b - a >= 10 - 1e-9 for a, b in zip(x, x[1:]))


def test_spacing_leaves_already_spaced_positions_alone():
    assert space_in_order([0, 20, 40], 10) == pytest.approx([0, 20, 40])
    assert space_in_order([], 10) == []


def test_point_at_walks_the_outline_with_an_outward_normal():
    """Clockwise on screen (y down): the outward normal of the top edge points
    up, of the right edge right; arc length wraps around."""
    (p, n) = point_at(SQUARE, 500)
    assert p == pytest.approx((500, 0)) and n == pytest.approx((0, -1))
    (p, n) = point_at(SQUARE, 1500)
    assert p == pytest.approx((1000, 500)) and n == pytest.approx((1, 0))
    (p, n) = point_at(SQUARE, 4500)                       # wraps to 500
    assert p == pytest.approx((500, 0))


def test_point_at_skips_zero_length_segments():
    poly = [[0, 0], [1000, 0], [1000, 0], [1000, 1000], [0, 1000]]
    (p, n) = point_at(poly, 1500)
    assert p == pytest.approx((1000, 500)) and n == pytest.approx((1, 0))


def test_ring_targets_spread_bunched_callouts_outside_in_order():
    pts = [(100, 10), (110, 10), (120, 10)]               # bunched under the top edge
    out = ring_targets(pts, SQUARE, offset=50, d=40)
    xs = [spot[0] for spot, _, _ in out]
    assert xs == pytest.approx([70, 110, 150])
    assert all(spot[1] == pytest.approx(-50) for spot, _, _ in out)   # outside
    assert all(n == pytest.approx((0, -1)) for _, n, _ in out)


def test_ring_targets_unwrap_past_the_start():
    """Number order is contour order clockwise from band 0's first balloon,
    which may sit late on the outline: the chain is unwrapped from it so a
    later balloon near vertex 0 is not dragged back across the ring."""
    pts = [(500, 10), (990, 500), (500, 990), (10, 500), (100, 10)]
    out = ring_targets(pts, SQUARE, offset=50, d=40)
    assert [b for _, _, b in out] == pytest.approx(
        [(500, 0), (1000, 500), (500, 1000), (0, 500), (100, 0)])
```

- [ ] **Step 2: Run, expect FAIL** (`No module named 'app.pipeline.ring'`).

- [ ] **Step 3: Implement** `app/pipeline/ring.py`:

```python
"""Bubbles on a ring around a part (F3,
docs/plans/2026-12-07-f3-ring-placement-design.md §2): the geometry, pure.

The client read bubbles out of number order because each bubble went to the
nearest blank spot on its own. Here the outer-band bubbles take their
callouts' positions along the part's outline, pushed outward, and are spread
along it without ever changing their order -- so the ring reads in number
order and leaders run roughly straight out, without crossing. Python only:
the review UI never re-places a bubble."""
import math

PLACEMENT = "ring-v1"
RING_GAP_PT = 7.0       # bubble rim to outline: today's lead (half of gap_pt 14)


def _isotonic(y):
    """The least-squares non-decreasing fit of y (pool adjacent violators)."""
    blocks = []                                   # [sum, count]
    for v in y:
        blocks.append([v, 1])
        while len(blocks) > 1 and blocks[-2][0] * blocks[-1][1] > blocks[-1][0] * blocks[-2][1]:
            s, c = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += c
    out = []
    for s, c in blocks:
        out += [s / c] * c
    return out


def space_in_order(s, d):
    """x minimising sum (x_i - s_i)^2 subject to x_{i+1} - x_i >= d: isotonic
    regression on s_i - i*d. Never reorders, moves each point as little as
    the spacing allows."""
    fit = _isotonic([v - i * d for i, v in enumerate(s)])
    return [v + i * d for i, v in enumerate(fit)]


def _segments(poly):
    n = len(poly)
    segs, cum = [], [0.0]
    for j in range(n):
        a, b = poly[j], poly[(j + 1) % n]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        segs.append((a, b, length))
        cum.append(cum[-1] + length)
    return segs, cum


def point_at(poly, s):
    """(point, outward unit normal) at arc length s along the outline, wrapped.
    The outline is clockwise on screen with y down, so the interior lies to the
    right of travel and outward is (dy, -dx). Zero-length segments (a traced
    outline can repeat a vertex) are skipped."""
    segs, cum = _segments(poly)
    total = cum[-1]
    s = s % total if total > 0 else 0.0
    last = None
    for j, (a, b, length) in enumerate(segs):
        if length <= 0:
            continue
        last = (a, b, length)
        if s <= cum[j + 1]:
            t = (s - cum[j]) / length
            dx, dy = b[0] - a[0], b[1] - a[1]
            return (a[0] + t * dx, a[1] + t * dy), (dy / length, -dx / length)
    a, b, length = last                           # s == total after float wrap
    return (float(b[0]), float(b[1])), ((b[1] - a[1]) / length, -(b[0] - a[0]) / length)


def ring_targets(points, poly, offset, d):
    """[(spot, normal, base)] for `points` (the outer band's anchors, in
    NUMBER order): base = the point on the outline at the spaced arc position,
    spot = base pushed `offset` outward along its normal. Arc positions are
    each anchor's nearest outline point, unwrapped from the first anchor so
    the chain never doubles back, then spread to at least `d` apart."""
    from app.pipeline.numbering import _contour_pos
    if not points:
        return []
    segs, cum = _segments(poly)
    total = cum[-1]
    s = []
    for p in points:
        j, t, _ = _contour_pos(p, poly)
        s.append(cum[j] + t * segs[j][2])
    s = [v if v >= s[0] else v + total for v in s]
    out = []
    for x in space_in_order(s, d):
        base, n = point_at(poly, x)
        out.append(((base[0] + n[0] * offset, base[1] + n[1] * offset), n, base))
    return out
```

- [ ] **Step 4: Run `tests/test_ring.py`, expect PASS.**

- [ ] **Step 5: Commit** `app/pipeline/ring.py tests/test_ring.py`, "Add the ring geometry for order-preserving bubbles (F3)".

### Task 2: the ring pass in `place_balloons`

**Files:**
- Modify: `app/pipeline/place.py`
- Test: `tests/test_place_ring.py` (create; read `tests/test_place_whitespace.py` for how it builds characteristics and an `InkMap` from a numpy array)

- [ ] **Step 1: Failing tests**

```python
import numpy as np

from app.models import Characteristic
from app.pipeline.place import InkMap, place_balloons

DPI = 300
SQ = [[500, 500], [1500, 500], [1500, 1500], [500, 1500]]
VIEWS = [[500, 500, 1500, 1500]]


def _c(pos, x, y):
    return Characteristic(pos=pos, id=f"r{pos}",
                          target_region=(x - 20, y - 10, x + 20, y + 10))


def _rows():
    # Outer band: just inside each edge, numbered clockwise from the top;
    # one inner callout at the centre.
    return [_c(1, 800, 530), _c(2, 1470, 900), _c(3, 1100, 1470), _c(4, 530, 1100),
            _c(5, 1000, 1000)]


def test_outer_band_bubbles_go_outside_the_outline_in_number_order():
    rows, stats = _rows(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(np.zeros((2000, 2000), dtype=bool)),
                   views=VIEWS, outlines=[SQ], stats=stats)
    b = {r.pos: r.balloon_xy for r in rows}
    assert b[1][1] < 500 and b[2][0] > 1500 and b[3][1] > 1500 and b[4][0] < 500
    assert 500 < b[5][0] < 1500 and 500 < b[5][1] < 1500     # inner: stays inside
    assert stats["ring_bubbles"] == 4 and stats["ring_fallback"] == 0


def test_nearest_placement_is_today_s_placement():
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ], placement="nearest")
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


def test_without_outlines_placement_is_unchanged():
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=None)
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]


def test_a_blocked_ring_falls_back_and_is_counted():
    """Ink everywhere outside the part: no ring spot is blank, so each outer
    balloon is placed by today's search instead -- never left unplaced."""
    dark = np.ones((2000, 2000), dtype=bool)
    dark[500:1500, 500:1500] = False
    rows, stats = _rows(), {}
    place_balloons(rows, dpi=DPI, ink=InkMap(dark), views=VIEWS, outlines=[SQ], stats=stats)
    assert stats["ring_bubbles"] == 0 and stats["ring_fallback"] == 4
    assert all(r.balloon_xy is not None for r in rows)


def test_a_broken_ring_pass_never_fails_placement(monkeypatch):
    import app.pipeline.ring as ring
    monkeypatch.setattr(ring, "ring_targets", lambda *a, **k: 1 / 0)
    a, b = _rows(), _rows()
    ink = InkMap(np.zeros((2000, 2000), dtype=bool))
    place_balloons(a, dpi=DPI, ink=ink, views=VIEWS, outlines=[SQ])
    place_balloons(b, dpi=DPI, ink=ink)
    assert [r.balloon_xy for r in a] == [r.balloon_xy for r in b]
```

- [ ] **Step 2: Run, expect FAIL** (`unexpected keyword argument 'views'`).

- [ ] **Step 3: Implement.**

  `place_balloons(chars, dpi=300, gap_pt=14.0, margin=10, offset=None, ink=None, reach_pt=120.0, clearance_pt=3.0, short_side_pt=None, views=None, title_box=None, outlines=None, placement="ring", stats=None)`. Its docstring gains a paragraph: the ring pass (F3), when it runs, and that `placement="nearest"` or no views/outlines means today's placement exactly.

  After `r`, `boxes` and `placed = []` are set:

```python
    pad = r + clearance_pt * dpi / 72.0
    ring_spots = {}
    if stats is not None:
        stats.update(ring_bubbles=0, ring_fallback=0, radius_px=r)
    if placement == "ring" and ink is not None and views and outlines:
        try:
            ring_spots = _ring_pass(chars, views, title_box, outlines, ink, pad,
                                    gap_px=RING_GAP_PT * dpi / 72.0,
                                    reach=reach_pt * dpi / 72.0,
                                    boxes=boxes, margin=margin, stats=stats)
        except Exception:  # noqa: BLE001 -- placement must never fail a drawing
            ring_spots = {}
            if stats is not None:
                stats.update(ring_bubbles=0, ring_fallback=0)
    placed.extend(ring_spots.values())
    for c in chars:
        if id(c) in ring_spots:
            c.balloon_xy = ring_spots[id(c)]
            continue
        ... (the existing loop body, unchanged)
```

  The ring pass:

```python
def _ring_pass(chars, views, title_box, outlines, ink, pad, gap_px, reach, boxes,
               margin, stats):
    """{id(c): spot} for the outer-band balloons of every outlined view (F3
    design §2): their callouts' outline positions, spread in number order,
    pushed outward; a blocked spot is nudged outward by pad/2 steps within
    `reach` of the outline, else that balloon is left to today's search and
    counted. Views are assigned exactly as numbering assigns them."""
    from app.pipeline import numbering
    from app.pipeline.ring import ring_targets
    groups = {}
    for c in chars:
        if not c.target_region:
            continue
        p = numbering.point_of(c)
        if title_box and numbering._contains(title_box, p):
            continue
        groups.setdefault(numbering._assign(p, views), []).append(c)
    spots, placed = {}, []
    for v, members in groups.items():
        poly = outlines[v] if isinstance(outlines, (list, tuple)) and v < len(outlines) else None
        if not numbering._outline_ok(poly):
            continue
        pts = [numbering.point_of(c) for c in members]
        bands, _, _ = numbering._outline_bands(list(range(len(members))), pts, poly)
        outer = sorted((members[i] for i in bands[0]), key=lambda c: c.pos)
        targets = ring_targets([numbering.point_of(c) for c in outer], poly,
                               offset=pad + gap_px, d=2 * pad)
        for c, (spot, n, base) in zip(outer, targets):
            hit, k = None, 0
            while True:
                x, y = spot[0] + n[0] * k * pad / 2, spot[1] + n[1] * k * pad / 2
                if math.hypot(x - base[0], y - base[1]) > reach:
                    break
                circle = (x - pad, y - pad, x + pad, y + pad)
                if ink.inside_page(circle, margin) and ink.ink_in(circle) == 0 \
                        and _is_clear((x, y), pad, boxes, placed, c.target_region):
                    hit = (x, y)
                    break
                k += 1
            if hit is not None:
                spots[id(c)] = hit
                placed.append(hit)
            if stats is not None:
                stats["ring_bubbles" if hit is not None else "ring_fallback"] += 1
    return spots
```

  Import `RING_GAP_PT` from `app.pipeline.ring` at the top of `place.py`. `math` is already imported. (In the never-fatal handler, a ring pass that raised part-way may have bumped `stats`; the handler resets them.)

- [ ] **Step 4: Run `tests/test_place_ring.py tests/test_place.py tests/test_place_whitespace.py tests/test_place_overlap.py`, expect PASS.** If the first test's geometry fails, check `r` and `pad` at dpi 300 (`style_for_page(None)`). If a ring spot does not fit inside the 2000 px page, widen the test page, never the constants, and report it.

- [ ] **Step 5: Commit** `app/pipeline/place.py tests/test_place_ring.py`, "Place outer-band bubbles on a ring in number order (F3)".

### Task 3: extract, refresh and export use the ring; provenance

**Files:**
- Modify: `app/pipeline/extract.py` (the `place_balloons(results, ...)` call, ~line 543), `export_share.py` (`refresh_result`, `export_one`, `export_run`, `main`), `app/eval/runner.py` (~line 539, beside `"numbering"`), `app/review/header.py` (~line 44, beside `"numbering"`)
- Test: `tests/test_plain_rect.py` (refresh_result tests), the tests of `runner`'s `RunConfig.extra` and of the review header (grep `"numbering"` in tests/)

- [ ] **Step 1: Failing tests.**
  - `refresh_result(rows, pdf, scale, views_out=vo, place_stats_out=st)` on `_outlined_page` (in `tests/test_plain_rect.py`) fills `st` with `ring_bubbles`, `ring_fallback` and `radius_px`. `refresh_result(..., placement="nearest")` gives `ring_bubbles == 0`, and its rows' `balloon_xy` equal those from `rule="v2"`, where no outlines exist. `placement="sideways"` raises ValueError.
  - `export_share.main` / `export_run` pass `--placement` through: spy on `refresh_rows` as the existing CLI tests do. The default is `"ring"`.
  - `RunConfig.extra["placement"] == "ring-v1"`, and the review header records `"placement": "ring-v1"`, next to the existing numbering assertions.
  - `extract` places the outer band on the ring: in `tests/test_extract_policy.py`'s synthetic ink-page test (`test_extract_ships_v2_and_stores_no_ink_part`, which now asserts outlines), assert that at least one row's `balloon_xy` lies outside its view's outline polygon (use `numbering._inside_poly`).

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Implement.**
  - `extract.py`: `place_balloons(results, dpi=render.dpi, ink=ink, short_side_pt=short_side, views=views, title_box=title_box, outlines=outlines)`. The suggestions' call stays as is: no ring for the tray.
  - `export_share.refresh_result`:
    - new parameters `placement: str = "ring"` and `place_stats_out=None`;
    - refuse anything but `"ring"` / `"nearest"` with ValueError, next to the `rule` check;
    - the confirmed rows' call becomes `place_balloons(kept, ..., views=views, title_box=title_box, outlines=outlines, placement=placement, stats=place_stats_out)`; the suggestions' call is unchanged;
    - the docstring gains the `placement` paragraph.
  - `refresh_rows`, `export_one` and `export_run` take and pass `placement="ring"`. `main` gets `--placement {ring,nearest}`, default `ring`, help "nearest = the pre-F3 placement, for the visual comparison only".
  - `runner.py`: add `"placement": PLACEMENT` beside `"numbering": NUMBERING`, importing `PLACEMENT` from `app.pipeline.ring`. `header.py`: the same. If a test pins the exact `RunConfig.extra` key set, extend it. Recording a new key means every dump predicted from now on differs in config from earlier dumps, exactly as the numbering key did when it was added; say so in the commit body.

- [ ] **Step 4: Run** `tests/test_plain_rect.py tests/test_extract_policy.py tests/test_campaign_build.py tests/test_feedback_class_check_cli.py`, plus the runner/header test files. **Expect PASS.**

- [ ] **Step 5: Commit** "Ring placement at extraction and export; record it in run configs (F3)".

### Task 4: bubble metrics in `numbering_check`

**Files:**
- Modify: `app/eval/numbering_metrics.py`, `numbering_check.py`
- Test: `tests/test_numbering_metrics.py`, `tests/test_numbering_check.py`

- [ ] **Step 1: Failing tests.**

```python
def test_leader_crossings_counts_crossing_pairs_only():
    from app.eval.numbering_metrics import leader_crossings
    from app.models import Characteristic

    def c(bx, by, tx, ty):
        return Characteristic(pos=1, balloon_xy=(bx, by),
                              target_region=(tx - 1, ty - 1, tx + 1, ty + 1))
    crossed = [c(0, 0, 10, 10), c(10, 0, 0, 10)]     # an X
    apart = [c(0, 0, 0, 10), c(10, 0, 10, 10)]       # two parallels
    assert leader_crossings(crossed) == 1 and leader_crossings(apart) == 0


def test_bubbles_on_ink_and_leader_length():
    import numpy as np
    from app.eval.numbering_metrics import bubbles_on_ink, leader_stats
    from app.models import Characteristic
    from app.pipeline.place import InkMap
    dark = np.zeros((100, 100), dtype=bool)
    dark[40:60, 40:60] = True
    rows = [Characteristic(pos=1, balloon_xy=(50, 50), target_region=(49, 79, 51, 81)),
            Characteristic(pos=2, balloon_xy=(10, 10), target_region=(9, 29, 11, 31))]
    assert bubbles_on_ink(rows, InkMap(dark, factor=1), r=5) == 1
    total, n = leader_stats(rows)
    assert n == 2 and total == 30 + 20
```

  In `tests/test_numbering_check.py`: `_measure` on the `outlined` fixture returns `counts["placement"]` with `{"ring": {...}, "nearest": {...}, "ring_bubbles", "ring_fallback"}`. Each side holds `leader_crossings`, `bubbles_on_ink`, `leader_px_sum`, `leader_n` and `rank` (`rank_stats` on bubble centres in pos order). `_Totals` sums them, `done()` adds `leader_mean_mm` per side, and `line()` appends `crossings nearest/ring a/b on_ink a/b leader_mm a/b bubble_hs a/b ring n fallback m`. Spy that the second refresh runs with `placement="nearest"`.

- [ ] **Step 2: Run, expect FAIL.**

- [ ] **Step 3: Implement.**
  - `numbering_metrics.py`:
    - `leader_crossings(rows)`: segments bubble → callout centre, for rows with both. Count pairs that properly intersect, by strict orientation tests; touching or collinear does not count.
    - `bubbles_on_ink(rows, ink, r)`: rows whose `balloon_xy` circle box of radius r has `ink.ink_in(...) > 0`.
    - `leader_stats(rows) -> (total_px, n)`: the sum of bubble-to-callout-centre distances and their count. The mean is pooled later; px convert to mm with `/ scale * 25.4 / 72`.
  - `numbering_check._measure`:
    - pass `place_stats_out=pst` and `page_out=<tmp png>` to the existing v4 refresh. Use a `tempfile.TemporaryDirectory()` around the measurement, never a path inside the client root;
    - run a SECOND `refresh_result` on fresh deep copies with the same arguments plus `placement="nearest"`;
    - build `InkMap.from_image` from the saved page, and take `r` from `pst["radius_px"]`;
    - fill `counts["placement"]` as tested: `rank` from `rank_stats([r.balloon_xy for r in sorted(rows, key=lambda r: r.pos)])`;
    - add the scale-converted totals in `_Totals.done()`;
    - extend the module docstring with one paragraph: F3 placement metrics, on the same v4 numbering, nearest against ring; no identity check needed, since `balloon_xy` never reaches scoring.

- [ ] **Step 4: Run `tests/test_numbering_metrics.py tests/test_numbering_check.py`, expect PASS.**

- [ ] **Step 5: Commit** "Measure nearest against ring placement in numbering_check (F3)".

### Task 5: operator script, full suite, merge

- [ ] **Step 1:** The controller writes `feedback/f15/measure.sh` (git-ignored) from `feedback/f14/measure.sh`:
  - registration → the F3 design;
  - `numbering_check.py` output `numbering-check-f15.json`, manifest `$HOME/f15-manifest.json`;
  - NO identity twins and no scoring;
  - renders `--placement ring --out "$HOME/f15-renders/ring"` and `--placement nearest --out "$HOME/f15-renders/nearest"`, each folder emptied first.
- [ ] **Step 2:** Full suite (command in the header). Expect 0 failed.
- [ ] **Step 3:** Merge `feature/f3-ring-placement` into `main` locally (`--no-ff`, no push). Hand the operator `cd /home/clemi/mci/sindri && bash feedback/f15/measure.sh`.

---

## Self-review

* **Spec coverage:**
  - §2.1–2.2 ring points, spacing → T1 (`ring_targets`, `space_in_order`, `point_at`);
  - §2.3 validity, nudge, fallback → T2;
  - §2.4 unchanged rows, second pass → T2 (the existing loop skips only ring-placed rows);
  - §2.5 leaders, style, `PLACEMENT` → T1 constant, T3 provenance;
  - §2.6 never fatal → T2;
  - §3 callers, `placement="nearest"` → T3;
  - §4 metrics → T4;
  - §5 keep rule → T5 and the operator.
* **Placeholders:** none. The test literals in T1 are worked: isotonic on y = [0, −5, −14, 0] pools the first three to −19/3, giving x = [−19/3, 11/3, 41/3, 30].
* **Names:** `PLACEMENT`, `RING_GAP_PT`, `space_in_order`, `point_at`, `ring_targets`, `_ring_pass`, `placement`, `stats` / `place_stats_out`, `ring_bubbles`, `ring_fallback`, `radius_px`, `leader_crossings`, `bubbles_on_ink`, `leader_stats`.
* **Spacing distance:** `d` = 2 × padded radius, which is exactly the centre distance `_is_clear` requires. The design's "2r + clearance" reads as that.
