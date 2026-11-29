# F1 Numbering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Number balloons per view (views in reading order) and, within a view, clockwise from the top-left, outside-in. The rule is identical in the pipeline, the export and the live review UI.

**Architecture:**
- A pure ordering core, `order_indices(points, ids, views, title_box)`, written in Python (`app/pipeline/numbering.py`) and JS (`app/static/js/numbering.js`) with only IEEE-exact arithmetic, and pinned by a seeded parity fuzzer.
- `app/pipeline/views.py` finds the views: ink islands first, callout clusters as the fallback.
- `extract.py` and `export_share.refresh_result` store `views`, `views_method` and `title_box` on the `ExtractionResult`. The `/open` payload carries them, and `state.js`'s `renumber()` orders by the same rule. With no views stored (records from before F1), the banded order applies.
- A registered measurement decides keep: long jumps old vs new, plus an identity re-score. It runs agent-side on the feedback drawings' `marks.json`, and operator-side through a new operator CLI, `numbering_check.py`.

**Tech Stack:** Python 3 + numpy (no scipy), pytest; vanilla ES modules + node `--test` (run inside pytest by `tests/test_js_state.py`).

**Spec:** `docs/plans/2026-11-29-f1-numbering-design.md`. Read it first; §3 is the exact rule.

---

## Working rules (every task)

- Work in the worktree, never on `main`. It has no `.venv`, so run Python as
  `/home/clemi/mci/sindri/.venv/bin/python -m pytest <paths> -q -p no:cacheprovider`. Node: `node --test tests/js/<f>.test.mjs`.
- Full suite in the FOREGROUND (about 2.5 min):
  `no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost /home/clemi/mci/sindri/.venv/bin/python -m pytest -q --ignore=tests/test_vlm_verify_region.py --deselect tests/test_campaign_ops_smoke.py -p no:cacheprovider`.
  The two `tests/test_title_block.py` failures in a worktree are environmental.
- `git add` and `git commit` are SEPARATE Bash calls; no `&&`, `;` or pipes. Trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No bare PDF-extension filename in a Bash command. Never name the client-data root in a command.
- **Synthetic values only** in tests and docs. Nothing from `feedback/` goes into a committed file. Part names never appear in committed code.
- TDD: test → see it fail for the stated reason → implement → pass → commit. One commit per task.
- Comments explain WHY, at the surrounding density.

## File map

| File | Change |
| --- | --- |
| `app/pipeline/numbering.py` (new) | `NUMBERING`, `order_indices`, `point_of`, `order` |
| `app/static/js/numbering.js` (new) | `orderIndices`, `pointOf`, `orderRows` |
| `app/pipeline/views.py` (new) | `detect_views`, `ink_views`, `cluster_views` |
| `app/models.py` | `ExtractionResult.views`, `views_method`, `title_box` |
| `app/pipeline/place.py` | `number_characteristics(..., views=None, title_box=None)` via `numbering.order` |
| `app/pipeline/extract.py` | detect views, number with them, store them |
| `app/eval/runner.py` | `_predict_extra` records `numbering` |
| `app/review/header.py` | `pipeline.numbering` |
| `app/batch/worker.py` | `result_payload` carries the three fields |
| `app/main.py` | `/open` extras carry them (`.get`, old results → None) |
| `export_share.py` | `refresh_result(..., views_out=None)` detects and numbers by views |
| `campaign_build.py` | stores `views_out` on the bundled result |
| `app/static/js/state.js` | `state.views` / `state.titleBox`; `renumber()` via `orderRows` |
| `app/eval/numbering_metrics.py` (new) | `jump_stats` (long jumps, path length) |
| `numbering_check.py` (new, operator CLI) | measurement on stored runs + feedback parts |
| tests | `tests/test_numbering.py`, `tests/test_views.py`, `tests/js/numbering.test.mjs`, `tests/js/fuzz_numbering.mjs`, `tests/test_numbering_parity.py`, `tests/test_numbering_metrics.py`, `tests/test_numbering_check.py`, plus additions in `tests/js/state.test.mjs` and the existing extract / refresh / payload tests |

Batches for review: **A** = Tasks 1-3 (rule + parity), **B** = Tasks 4-6 (views, pipeline, UI), **C** = Tasks 7-9 (measurement tooling, registration, docs).

---

### Task 1: The ordering core in Python

**Files:** Create `app/pipeline/numbering.py`, `tests/test_numbering.py`.

- [ ] **Step 1: Write the failing tests**

```python
"""The F1 numbering rule (docs/plans/2026-11-29-f1-numbering-design.md §3):
per view in reading order, clockwise from the top-left, outside-in; title
block last; no views -> the banded order. Pure, and mirrored in
app/static/js/numbering.js -- tests/test_numbering_parity.py pins the two."""
from app.pipeline.numbering import NUMBERING, order_indices

V = [0, 0, 100, 100]                      # one square view, centre (50, 50)


def ids(n):
    return [f"r{i}" for i in range(n)]


def test_no_views_is_the_banded_order():
    # Bands of 60 px on y (floor(y/60 + 0.5)), then x.
    pts = [(50, 100), (10, 100), (500, 10), (5, 200)]
    assert order_indices(pts, ids(4), None, None) == [2, 1, 0, 3]
    assert order_indices(pts, ids(4), [], None) == [2, 1, 0, 3]   # [] = no views too


def test_half_band_rounds_up_in_both_languages():
    # y = 30 is exactly half a band: floor(0.5 + 0.5) = band 1, like JS Math.round.
    assert order_indices([(0, 30), (100, 0)], ids(2), None, None) == [1, 0]


def test_outer_ring_runs_clockwise_from_the_top_left():
    # Points on the view's edge (ring 0): top-left, top-right, bottom-right,
    # bottom-left, given scrambled.
    pts = [(100, 100), (0, 0), (0, 100), (100, 0), (50, 0), (100, 50)]
    # t: TL 0, top-mid 1, TR 2, right-mid 3, BR 4, BL 6
    assert order_indices(pts, ids(6), [V], None) == [1, 4, 3, 5, 0, 2]


def test_outer_ring_before_inner_rings():
    centre, edge = (50, 50), (100, 50)
    assert order_indices([centre, edge], ids(2), [V], None) == [1, 0]


def test_views_in_reading_order_then_title_block_last():
    left, right, below = [0, 0, 100, 100], [200, 5, 300, 100], [0, 300, 100, 400]
    title = [200, 300, 300, 400]
    pts = [(250, 350), (50, 350), (250, 50), (50, 50)]   # title, below, right, left
    assert order_indices(pts, ids(4), [below, right, left], title) == [3, 2, 1, 0]


def test_smallest_containing_view_wins_and_outsiders_go_to_the_nearest():
    big, small = [0, 0, 1000, 1000], [400, 400, 600, 600]
    far = [2000, 0, 2100, 100]
    # (500, 500) is in both: the small one. (1900, 50) is in none: nearest is `far`.
    out = order_indices([(1900, 50), (500, 500), (10, 10)], ids(3), [big, small, far], None)
    # reading order of views: big (top 0, left 0), far (top 0, left 2000), small (top 400)
    # big holds (10,10); far holds (1900,50); small holds (500,500)
    assert out == [2, 0, 1]


def test_ties_break_on_y_then_x_then_id():
    pts = [(50, 50), (50, 50)]
    assert order_indices(pts, ["b", "a"], [V], None) == [1, 0]


def test_the_version_is_recorded():
    assert NUMBERING == "views-spiral-v1"
```

- [ ] **Step 2: See them fail.** Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_numbering.py -q -p no:cacheprovider`. Expected: `ModuleNotFoundError: No module named 'app.pipeline.numbering'`.

- [ ] **Step 3: Implement** `app/pipeline/numbering.py`:

```python
"""Balloon numbering order (F1, docs/plans/2026-11-29-f1-numbering-design.md §3).

Per view in reading order of the view boxes; inside a view clockwise from the
top-left corner, outside-in (a "snail"); title-block rows last; no views ->
the banded raster order every record before F1 carries.

Mirrored line for line in app/static/js/numbering.js and pinned by
tests/test_numbering_parity.py, so the pipeline, the export and the live
review UI agree. That is why only + - * /, floor, min, max, abs and
comparisons appear here: they are IEEE-exact in CPython and V8, where atan2
or sqrt may differ in the last digit and flip a tie."""
import math
from typing import List, Optional, Sequence

NUMBERING = "views-spiral-v1"
BAND_PX = 60          # the banded fallback's row height, as before F1
RINGS = 3             # outer / middle / core
VIEW_BAND_FRAC = 0.1  # views whose tops lie within 10% of the views' extent share a row


def _band(y: float, h: float) -> int:
    # floor(q + 0.5), not round(): Python rounds half to even, JS half up.
    return math.floor(y / h + 0.5)


def _contains(b, p) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def _area(b) -> float:
    return (b[2] - b[0]) * (b[3] - b[1])


def _dist2(b, p) -> float:
    dx = max(b[0] - p[0], 0.0, p[0] - b[2])
    dy = max(b[1] - p[1], 0.0, p[1] - b[3])
    return dx * dx + dy * dy


def _assign(p, views) -> int:
    inside = [i for i, b in enumerate(views) if _contains(b, p)]
    if inside:
        return min(inside, key=lambda i: (_area(views[i]), i))
    return min(range(len(views)), key=lambda i: (_dist2(views[i], p), _area(views[i]), i))


def _perimeter(px: float, py: float) -> float:
    # Clockwise from the top-left corner along the unit square; at a corner
    # both adjacent edges give the same value.
    if py == -1.0 and px < 1.0:
        return px + 1.0
    if px == 1.0 and py < 1.0:
        return 2.0 + (py + 1.0)
    if py == 1.0 and px > -1.0:
        return 4.0 + (1.0 - px)
    return 6.0 + (1.0 - py)


def _spiral_key(p, b):
    hw, hh = (b[2] - b[0]) / 2.0, (b[3] - b[1]) / 2.0
    ux = 0.0 if hw <= 0 else min(1.0, max(-1.0, (p[0] - (b[0] + hw)) / hw))
    uy = 0.0 if hh <= 0 else min(1.0, max(-1.0, (p[1] - (b[1] + hh)) / hh))
    s = max(abs(ux), abs(uy))
    ring = min(RINGS - 1, math.floor((1.0 - s) * RINGS))
    t = 0.0 if s == 0 else _perimeter(ux / s, uy / s)
    return (ring, t)


def order_indices(points: Sequence, ids: Sequence[str], views: Optional[List],
                  title_box: Optional[Sequence]) -> List[int]:
    """Indices of `points` in numbering order. `points[i]` is row i's anchor
    centre (see point_of); `ids[i]` breaks exact ties."""
    n = len(points)
    if not views:
        return sorted(range(n), key=lambda i: (_band(points[i][1], BAND_PX), points[i][0],
                                               points[i][1], ids[i]))
    top = min(b[1] for b in views)
    band_h = (max(b[3] for b in views) - top) * VIEW_BAND_FRAC
    rank = sorted(range(len(views)), key=lambda v: (
        0 if band_h <= 0 else math.floor((views[v][1] - top) / band_h),
        views[v][0], v))
    pos_of = {v: k for k, v in enumerate(rank)}
    title_group = len(views)

    def key(i):
        p = points[i]
        if title_box is not None and _contains(title_box, p):
            return (title_group, _band(p[1], BAND_PX), p[0], p[1], p[0], ids[i])
        v = _assign(p, views)
        ring, t = _spiral_key(p, views[v])
        return (pos_of[v], ring, t, p[1], p[0], ids[i])
    return sorted(range(n), key=key)


def point_of(row) -> tuple:
    """A row's sort point: anchor centre, else bubble, else the origin -- the
    same fallback state.js has always used."""
    get = (lambda k: row.get(k)) if isinstance(row, dict) else (lambda k: getattr(row, k, None))
    b, xy = get("target_region"), get("balloon_xy")
    if b is not None:
        return ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
    if xy is not None:
        return (float(xy[0]), float(xy[1]))
    return (0.0, 0.0)


def order(rows, views=None, title_box=None) -> list:
    """`rows` (Characteristics or dicts) in numbering order."""
    get_id = (lambda r: r.get("id") or "") if rows and isinstance(rows[0], dict) \
        else (lambda r: getattr(r, "id", "") or "")
    idx = order_indices([point_of(r) for r in rows], [get_id(r) for r in rows],
                        views, title_box)
    return [rows[i] for i in idx]
```

> Note: the title-group key is padded to six elements, so the tuples compare cleanly against view keys. The group index comes first, so the two kinds never compare past element 0.

- [ ] **Step 4: See them pass**, same command.
- [ ] **Step 5: Commit**

```bash
git add app/pipeline/numbering.py tests/test_numbering.py
```
```bash
git commit -m "Add the F1 numbering rule: per view, clockwise, outside-in

Pure and IEEE-exact so the JS mirror can match it bit for bit; no views
keeps the banded order (floor(y/60 + 0.5), the JS rounding).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: The JS mirror

**Files:** Create `app/static/js/numbering.js`, `tests/js/numbering.test.mjs`.

- [ ] **Step 1: Write the failing tests.** These are the same cases as Task 1, in node:

```js
// The F1 numbering rule's JS mirror (docs/plans/2026-11-29-f1-numbering-design.md §3).
// Same cases as tests/test_numbering.py; tests/test_numbering_parity.py fuzzes both.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { orderIndices, orderRows, pointOf } from '../../app/static/js/numbering.js';

const V = [0, 0, 100, 100];
const ids = (n) => Array.from({ length: n }, (_, i) => `r${i}`);

test('no views is the banded order', () => {
  const pts = [[50, 100], [10, 100], [500, 10], [5, 200]];
  assert.deepEqual(orderIndices(pts, ids(4), null, null), [2, 1, 0, 3]);
  assert.deepEqual(orderIndices(pts, ids(4), [], null), [2, 1, 0, 3]);
});

test('half band rounds up', () => {
  assert.deepEqual(orderIndices([[0, 30], [100, 0]], ids(2), null, null), [1, 0]);
});

test('outer ring runs clockwise from the top-left', () => {
  const pts = [[100, 100], [0, 0], [0, 100], [100, 0], [50, 0], [100, 50]];
  assert.deepEqual(orderIndices(pts, ids(6), [V], null), [1, 4, 3, 5, 0, 2]);
});

test('outer ring before inner rings', () => {
  assert.deepEqual(orderIndices([[50, 50], [100, 50]], ids(2), [V], null), [1, 0]);
});

test('views in reading order, title block last', () => {
  const left = [0, 0, 100, 100], right = [200, 5, 300, 100], below = [0, 300, 100, 400];
  const title = [200, 300, 300, 400];
  const pts = [[250, 350], [50, 350], [250, 50], [50, 50]];
  assert.deepEqual(orderIndices(pts, ids(4), [below, right, left], title), [3, 2, 1, 0]);
});

test('smallest containing view wins, outsiders go to the nearest', () => {
  const big = [0, 0, 1000, 1000], small = [400, 400, 600, 600], far = [2000, 0, 2100, 100];
  assert.deepEqual(orderIndices([[1900, 50], [500, 500], [10, 10]], ids(3), [big, small, far], null),
                   [2, 0, 1]);
});

test('ties break on y, x, then id', () => {
  assert.deepEqual(orderIndices([[50, 50], [50, 50]], ['b', 'a'], [V], null), [1, 0]);
});

test('pointOf: anchor centre, else bubble, else origin', () => {
  assert.deepEqual(pointOf({ target_region: [0, 0, 10, 20], balloon_xy: [99, 99] }), [5, 10]);
  assert.deepEqual(pointOf({ target_region: null, balloon_xy: [3, 4] }), [3, 4]);
  assert.deepEqual(pointOf({}), [0, 0]);
});

test('orderRows returns the rows themselves in order', () => {
  const a = { id: 'a', target_region: [90, 0, 110, 10] }, b = { id: 'b', target_region: [0, 0, 10, 10] };
  assert.deepEqual(orderRows([a, b], null, null).map((r) => r.id), ['b', 'a']);
});
```

- [ ] **Step 2: See them fail.** Run `node --test tests/js/numbering.test.mjs`. Expected: `ERR_MODULE_NOT_FOUND`.

- [ ] **Step 3: Implement** `app/static/js/numbering.js`:

```js
// Balloon numbering order (F1, docs/plans/2026-11-29-f1-numbering-design.md §3).
// Line-for-line mirror of app/pipeline/numbering.py, pinned by
// tests/test_numbering_parity.py: the live review UI must number exactly as
// the pipeline and the export do. Only + - * /, floor, min, max, abs and
// comparisons -- IEEE-exact in V8 and CPython; atan2/sqrt could flip a tie.

export const NUMBERING = 'views-spiral-v1';
const BAND_PX = 60;
const RINGS = 3;
const VIEW_BAND_FRAC = 0.1;

// Math.floor(q + 0.5), the same expression numbering.py uses (Python's round
// is half-to-even, so neither side uses its native rounding).
const band = (y, h) => Math.floor(y / h + 0.5);
const contains = (b, p) => b[0] <= p[0] && p[0] <= b[2] && b[1] <= p[1] && p[1] <= b[3];
const area = (b) => (b[2] - b[0]) * (b[3] - b[1]);
function dist2(b, p) {
  const dx = Math.max(b[0] - p[0], 0, p[0] - b[2]);
  const dy = Math.max(b[1] - p[1], 0, p[1] - b[3]);
  return dx * dx + dy * dy;
}

// Lexicographic tuple compare; strings compare by code unit like Python's str.
function cmp(a, b) {
  for (let k = 0; k < a.length; k++) {
    if (a[k] < b[k]) return -1;
    if (a[k] > b[k]) return 1;
  }
  return 0;
}

function assign(p, views) {
  let best = -1, bestKey = null;
  views.forEach((b, i) => {
    if (!contains(b, p)) return;
    const k = [area(b), i];
    if (best < 0 || cmp(k, bestKey) < 0) { best = i; bestKey = k; }
  });
  if (best >= 0) return best;
  views.forEach((b, i) => {
    const k = [dist2(b, p), area(b), i];
    if (best < 0 || cmp(k, bestKey) < 0) { best = i; bestKey = k; }
  });
  return best;
}

function perimeter(px, py) {
  if (py === -1 && px < 1) return px + 1;
  if (px === 1 && py < 1) return 2 + (py + 1);
  if (py === 1 && px > -1) return 4 + (1 - px);
  return 6 + (1 - py);
}

function spiralKey(p, b) {
  const hw = (b[2] - b[0]) / 2, hh = (b[3] - b[1]) / 2;
  const ux = hw <= 0 ? 0 : Math.min(1, Math.max(-1, (p[0] - (b[0] + hw)) / hw));
  const uy = hh <= 0 ? 0 : Math.min(1, Math.max(-1, (p[1] - (b[1] + hh)) / hh));
  const s = Math.max(Math.abs(ux), Math.abs(uy));
  const ring = Math.min(RINGS - 1, Math.floor((1 - s) * RINGS));
  const t = s === 0 ? 0 : perimeter(ux / s, uy / s);
  return [ring, t];
}

export function orderIndices(points, ids, views, titleBox) {
  const idx = points.map((_, i) => i);
  if (!views || !views.length) {
    const key = (i) => [band(points[i][1], BAND_PX), points[i][0], points[i][1], ids[i]];
    return idx.sort((a, b) => cmp(key(a), key(b)));
  }
  const top = Math.min(...views.map((b) => b[1]));
  const bandH = (Math.max(...views.map((b) => b[3])) - top) * VIEW_BAND_FRAC;
  const vkey = (v) => [bandH <= 0 ? 0 : Math.floor((views[v][1] - top) / bandH), views[v][0], v];
  const rank = views.map((_, v) => v).sort((a, b) => cmp(vkey(a), vkey(b)));
  const posOf = new Map(rank.map((v, k) => [v, k]));
  const titleGroup = views.length;
  const key = (i) => {
    const p = points[i];
    if (titleBox && contains(titleBox, p)) {
      return [titleGroup, band(p[1], BAND_PX), p[0], p[1], p[0], ids[i]];
    }
    const v = assign(p, views);
    const [ring, t] = spiralKey(p, views[v]);
    return [posOf.get(v), ring, t, p[1], p[0], ids[i]];
  };
  const keys = idx.map(key);
  return idx.sort((a, b) => cmp(keys[a], keys[b]));
}

// Anchor centre, else bubble, else the origin -- the fallback renumber() has
// always used.
export function pointOf(r) {
  const b = r.target_region, xy = r.balloon_xy;
  if (b) return [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
  if (xy) return [Number(xy[0]), Number(xy[1])];
  return [0, 0];
}

export function orderRows(rows, views, titleBox) {
  const idx = orderIndices(rows.map(pointOf), rows.map((r) => r.id ?? ''), views, titleBox);
  return idx.map((i) => rows[i]);
}
```

- [ ] **Step 4: See them pass.**
- [ ] **Step 5: Commit**: `git add app/static/js/numbering.js tests/js/numbering.test.mjs`, then commit "Mirror the F1 numbering rule in JS" with a body naming the parity reason and the trailer.

---

### Task 3: The parity fuzzer

**Files:** Create `tests/js/fuzz_numbering.mjs`, `tests/test_numbering_parity.py`.

- [ ] **Step 1: Write the fuzzer** `tests/js/fuzz_numbering.mjs`:

```js
// Emits seeded random numbering cases with the JS order, one JSON document on
// stdout; tests/test_numbering_parity.py replays them through numbering.py.
// Coordinates are mostly multiples of 10 so points land EXACTLY on ring,
// band, edge and corner boundaries -- where a drifting mirror would differ.
import { orderIndices } from '../../app/static/js/numbering.js';

let s = Number(process.argv[2] || 1) >>> 0;
const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
const coord = (max) => (rnd() < 0.7 ? Math.floor(rnd() * (max / 10)) * 10 : rnd() * max);
function box(max) {
  const x0 = coord(max), y0 = coord(max);
  return [x0, y0, x0 + coord(max / 2), y0 + coord(max / 2)];
}

const N = Number(process.argv[3] || 400);
const cases = [];
for (let c = 0; c < N; c++) {
  const n = 1 + Math.floor(rnd() * 25);
  const points = Array.from({ length: n }, () => [coord(1000), coord(1000)]);
  // Some duplicate points, so the id tie-break is exercised.
  if (n > 2 && rnd() < 0.3) points[1] = [...points[0]];
  const ids = points.map((_, i) => `r${Math.floor(rnd() * 1000)}_${i}`);
  const r = rnd();
  const views = r < 0.15 ? null : r < 0.2 ? []
    : Array.from({ length: 1 + Math.floor(rnd() * 4) }, () => box(1000));
  const titleBox = rnd() < 0.4 ? box(1000) : null;
  cases.push({ points, ids, views, titleBox, order: orderIndices(points, ids, views, titleBox) });
}
process.stdout.write(JSON.stringify(cases));
```

`tests/test_numbering_parity.py`:

```python
"""The JS numbering mirror must order exactly as numbering.py does (F1 design
§5): the review UI renumbers live with the JS copy, the pipeline and export
with this one, and a drift would make the numbers a reviewer saw differ from
the exported ones. Skipped, not failed, without node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.pipeline.numbering import order_indices

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_js_and_python_order_identically(seed):
    r = subprocess.run(["node", str(ROOT / "tests" / "js" / "fuzz_numbering.mjs"), str(seed), "400"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    bad = [i for i, c in enumerate(json.loads(r.stdout))
           if order_indices([tuple(p) for p in c["points"]], c["ids"], c["views"],
                            c["titleBox"]) != c["order"]]
    assert bad == [], f"{len(bad)} cases differ, first: {bad[:5]}"
```

- [ ] **Step 2: Run the parity test.** Expected: pass. Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_numbering_parity.py -q -p no:cacheprovider`. If it fails, the two implementations differ: fix the side that departs from the spec §3. Never loosen the test.
- [ ] **Step 3: Prove it bites.** Temporarily change `RINGS = 3` to `RINGS = 2` in `numbering.js` only, re-run, and expect FAIL. Then `git checkout app/static/js/numbering.js` and re-run to expect a pass. Report the failure you saw; never commit the sabotage.
- [ ] **Step 4: Commit**: `git add tests/js/fuzz_numbering.mjs tests/test_numbering_parity.py`, then commit "Fuzz the numbering rule across JS and Python".

---

### Task 4: Finding the views

**Files:** Create `app/pipeline/views.py`, `tests/test_views.py`.

- [ ] **Step 1: Write the failing tests** on synthetic rasters. The scale is 300 dpi, so 1 mm ≈ 11.81 px.

```python
"""View detection for F1 numbering (design §4): ink islands with the sheet
frame and title block stripped, callout clusters as the fallback, never
raising. Synthetic rasters only."""
from PIL import Image, ImageDraw

from app.pipeline.views import cluster_views, detect_views

SCALE = 300 / 72.0          # px per pt
MM = SCALE * 72 / 25.4      # px per mm


def page(w_mm=420, h_mm=297):
    return Image.new("L", (int(w_mm * MM), int(h_mm * MM)), 255)


def rect(d, x0, y0, x1, y1, w=3):
    d.rectangle([x0 * MM, y0 * MM, x1 * MM, y1 * MM], outline=0, width=w)


def test_two_views_separated_by_paper_are_two_islands_inside_a_frame():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 10, 10, 410, 287)                  # sheet frame
    rect(d, 40, 40, 140, 140)                  # view 1
    rect(d, 220, 40, 330, 150)                 # view 2
    anchors = [(90 * MM, 90 * MM), (275 * MM, 95 * MM)]
    views, method = detect_views(im, None, anchors, SCALE)
    assert method == "ink" and len(views) == 2
    assert sorted(round(v[0] / MM) for v in views) == [40, 220]


def test_the_title_block_is_not_a_view():
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    title = (300 * MM, 240 * MM, 410 * MM, 287 * MM)
    d.rectangle(title, outline=0, width=3)
    views, method = detect_views(im, title, [(90 * MM, 90 * MM)], SCALE)
    assert method == "ink" and len(views) == 1


def test_a_line_bridging_two_views_merges_them():
    # Known limitation, pinned so a change to it is deliberate: a leader or
    # extension line across the gap joins the islands.
    im = page()
    d = ImageDraw.Draw(im)
    rect(d, 40, 40, 140, 140)
    rect(d, 220, 40, 330, 150)
    d.line([140 * MM, 90 * MM, 220 * MM, 90 * MM], fill=0, width=3)
    views, _ = detect_views(im, None, [(90 * MM, 90 * MM), (275 * MM, 95 * MM)], SCALE)
    assert len(views) == 1


def test_a_blank_page_falls_back_to_callout_clusters():
    anchors = [(50 * MM, 50 * MM), (60 * MM, 55 * MM), (300 * MM, 200 * MM)]
    views, method = detect_views(page(), None, anchors, SCALE)
    assert method == "clusters" and len(views) == 2


def test_clusters_join_within_25_mm_and_pad_by_5_mm():
    views = cluster_views([(0.0, 0.0), (20 * MM, 0.0), (100 * MM, 0.0)], MM)
    assert len(views) == 2
    first = min(views, key=lambda v: v[0])
    assert round(first[0] / MM) == -5 and round(first[2] / MM) == 25


def test_a_failure_yields_no_views_never_an_exception():
    assert detect_views(None, None, [], SCALE) == (None, None)
```

- [ ] **Step 2: See them fail.** Run `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_views.py -q -p no:cacheprovider`. Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Implement** `app/pipeline/views.py`:

```python
"""Where the views of a drawing are, for F1 numbering (design §4).

Ink islands first: the page's ink at ~1 mm cells, the sheet frame and the
title block cleared, dilated by a whitespace gap so extension and leader lines
join their view while blank paper keeps views apart, then 4-connected
components. If that yields nothing usable, single-linkage clusters of the
callout anchors. Never raises: on any failure, (None, None) -- the banded
order, as every pre-F1 record has. No scipy in the environment, so the flood
fill and dilation are numpy + a deque."""
from collections import deque
from typing import List, Optional, Sequence, Tuple

GAP_MM = 6.0            # whitespace that separates two views
MIN_AREA_MM2 = 100.0    # smaller islands are specks, not views
FRAME_SPAN = 0.8        # a cell row/column inked over 80% of the page is a frame line
FRAME_ZONE = 0.08       # ...and only counts within 8% of the page edge
TITLE_PAD_MM = 2.0
CLUSTER_MM = 25.0
CLUSTER_PAD_MM = 5.0


def cluster_views(anchors: Sequence[Tuple[float, float]], px_per_mm: float) -> List[list]:
    """Single-linkage clusters of anchor points (CLUSTER_MM), each as its
    bounding box padded by CLUSTER_PAD_MM, in the anchors' own units."""
    n = len(anchors)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    lim2 = (CLUSTER_MM * px_per_mm) ** 2
    for i in range(n):
        for j in range(i + 1, n):
            dx, dy = anchors[i][0] - anchors[j][0], anchors[i][1] - anchors[j][1]
            if dx * dx + dy * dy <= lim2:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(anchors[i])
    pad = CLUSTER_PAD_MM * px_per_mm
    return [[min(p[0] for p in g) - pad, min(p[1] for p in g) - pad,
             max(p[0] for p in g) + pad, max(p[1] for p in g) + pad]
            for g in groups.values()]


def _cells(image, cell: int):
    import numpy as np
    ink = np.asarray(image.convert("L")) < 170
    h, w = ink.shape
    H, W = -(-h // cell), -(-w // cell)
    pad = np.zeros((H * cell, W * cell), dtype=bool)
    pad[:h, :w] = ink
    return pad.reshape(H, cell, W, cell).any(axis=(1, 3))


def _strip_frame(g) -> None:
    H, W = g.shape
    rows = [r for r in range(H) if g[r].sum() >= FRAME_SPAN * W]
    cols = [c for c in range(W) if g[:, c].sum() >= FRAME_SPAN * H]
    zr, zc = int(H * FRAME_ZONE), int(W * FRAME_ZONE)
    top = [r for r in rows if r <= zr]
    bot = [r for r in rows if r >= H - 1 - zr]
    left = [c for c in cols if c <= zc]
    right = [c for c in cols if c >= W - 1 - zc]
    if top:
        g[:max(top) + 1, :] = False
    if bot:
        g[min(bot):, :] = False
    if left:
        g[:, :max(left) + 1] = False
    if right:
        g[:, min(right):] = False


def _dilate(g, r: int):
    import numpy as np
    H, W = g.shape
    s = np.pad(g.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    y0 = np.clip(np.arange(H) - r, 0, H)[:, None]
    y1 = np.clip(np.arange(H) + r + 1, 0, H)[:, None]
    x0 = np.clip(np.arange(W) - r, 0, W)[None, :]
    x1 = np.clip(np.arange(W) + r + 1, 0, W)[None, :]
    return (s[y1, x1] - s[y0, x1] - s[y1, x0] + s[y0, x0]) > 0


def ink_views(image, title_box, scale: float) -> List[list]:
    """View boxes (page pixels) from ink islands; [] when none survive."""
    import numpy as np
    px_per_mm = scale * 72.0 / 25.4
    cell = max(1, int(round(px_per_mm)))
    g = _cells(image, cell)
    _strip_frame(g)
    if title_box is not None:
        p = TITLE_PAD_MM * px_per_mm
        x0, y0 = int(max(0, title_box[0] - p) // cell), int(max(0, title_box[1] - p) // cell)
        x1, y1 = int((title_box[2] + p) // cell) + 1, int((title_box[3] + p) // cell) + 1
        g[y0:y1, x0:x1] = False
    grown = _dilate(g, max(1, int(round(GAP_MM * px_per_mm / cell))))
    H, W = g.shape
    label = np.zeros((H, W), dtype=np.int32)
    views, k = [], 0
    min_cells = MIN_AREA_MM2 * (px_per_mm / cell) ** 2
    for sy, sx in zip(*np.nonzero(grown)):
        if label[sy, sx]:
            continue
        k += 1
        label[sy, sx] = k
        q, ys, xs = deque([(sy, sx)]), [], []
        while q:
            y, x = q.popleft()
            if g[y, x]:
                ys.append(y)
                xs.append(x)
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < H and 0 <= nx < W and grown[ny, nx] and not label[ny, nx]:
                    label[ny, nx] = k
                    q.append((ny, nx))
        if not ys:
            continue
        bx0, by0, bx1, by1 = min(xs), min(ys), max(xs) + 1, max(ys) + 1
        if (bx1 - bx0) * (by1 - by0) < min_cells:
            continue
        views.append([float(bx0 * cell), float(by0 * cell),
                      float(min(bx1 * cell, image.width)), float(min(by1 * cell, image.height))])
    return views


def _inside(b, p) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def detect_views(image, title_box, anchors, scale: float) -> Tuple[Optional[list], Optional[str]]:
    """(views, method): method "ink" or "clusters"; (None, None) when neither
    works. Ink is unusable when it yields no view or fewer than half the
    anchors fall inside a view box."""
    try:
        try:
            views = ink_views(image, title_box, scale)
        except Exception:  # noqa: BLE001 -- any ink failure falls back
            views = []
        if views and (not anchors or 2 * sum(any(_inside(v, a) for v in views)
                                             for a in anchors) >= len(anchors)):
            return views, "ink"
        if anchors:
            return cluster_views(anchors, scale * 72.0 / 25.4), "clusters"
        return None, None
    except Exception:  # noqa: BLE001 -- numbering must never fail a drawing
        return None, None
```

- [ ] **Step 4: See them pass.** If a synthetic case fails because of the thresholds (e.g. the frame detection on a 3-px line at 1 mm cells), adjust the TEST geometry only when the test misdraws its own scene. Never tune a constant to make a test pass without saying so in the report.
- [ ] **Step 5: Commit**: `git add app/pipeline/views.py tests/test_views.py`, then commit "Find drawing views from ink islands, callout clusters as fallback".

---

### Task 5: Pipeline wiring: model, extract, refresh, payload, provenance

**Files:**
- Modify: `app/models.py` (`ExtractionResult`, after `render_scale` at line 138), `app/pipeline/place.py` (`number_characteristics`, line 156), `app/pipeline/extract.py` (lines ~491-523), `export_share.py` (`refresh_result`, line 86), `campaign_build.py` (lines ~86-93), `app/batch/worker.py` (`result_payload`, line 32), `app/main.py` (`/open` extras, line ~718), `app/eval/runner.py` (`_predict_extra`, line 512), `app/review/header.py` (`pipeline` block)
- Test: `tests/test_numbering.py` (additions), plus the existing test files for each touched function. Find them with `grep -rln "number_characteristics\|refresh_result\|result_payload\|_predict_extra\|build_header" tests/`.

- [ ] **Step 1: Write the failing tests** in the files that already test each function:

1. `ExtractionResult(characteristics=[]).views is None`, and so are `views_method` and `title_box`. A JSON round trip of a result with `views=[[0,0,10,10]]`, `views_method="ink"` and `title_box=[1,2,3,4]` preserves them. An old result JSON without the keys loads with `None`.
2. `number_characteristics(chars, views=[[0,0,100,100]])` numbers four synthetic Characteristics on the view's edge clockwise from the top-left (reuse Task 1's six-point geometry as `target_region` boxes of size 2 around each point). With no views it numbers banded.
3. `result_payload(result)` contains `views`, `views_method` and `title_box`.
4. `/open` serves them. Find the existing `/open` test in `tests/` with `grep -rn "api/documents/.*open" tests/` and extend it. A `result.json` without them serves `None`.
5. `_predict_extra()["numbering"] == "views-spiral-v1"`, and `build_header(...)["pipeline"]["numbering"] == "views-spiral-v1"`.
6. `refresh_result(..., views_out=vo)` fills `vo` with the keys `views`, `views_method` and `title_box`. Use the existing `refresh_result` test's synthetic drawing (`tests/fixtures/sample` + the PDF extension). With `views_out=None` the return value is unchanged.

Run them and see each fail (an AttributeError or KeyError, or an unexpected keyword).

- [ ] **Step 2: Implement.**

`app/models.py`, after `render_scale`:

```python
    # F1 numbering (docs/plans/2026-11-29-f1-numbering-design.md §4): the view
    # boxes the order was computed with, how they were found ("ink" or
    # "clusters"), and the title-block box whose rows number last. All render
    # pixels. None = not measured -- every result before F1 -- never a lying
    # [], and the review UI then keeps the banded order.
    views: Optional[List[Tuple[float, float, float, float]]] = None
    views_method: Optional[str] = None
    title_box: Optional[Tuple[float, float, float, float]] = None
```

`app/pipeline/place.py`:

```python
def number_characteristics(chars, band_tol: int = 60, views=None, title_box=None):
    """Assign pos = 1..N in F1 numbering order (app/pipeline/numbering.py):
    per view, clockwise, outside-in, title block last; with no views the
    banded order. Returns the ordered list (pos set in place). `band_tol` is
    kept for callers but the band is numbering.BAND_PX, the value JS shares."""
    from app.pipeline.numbering import order
    ordered = order(list(chars), views, title_box)
    for i, c in enumerate(ordered, start=1):
        c.pos = i
    return ordered
```

`app/pipeline/extract.py`, in the main path, replacing `number_characteristics(results)` right after `_policy_with_suggestions` (the detect_only branch keeps the plain call):

```python
    emit("place", "Placing balloons")
    title_box = tuple(tb_region.outer_box) if tb_region is not None else None
    from app.pipeline.numbering import point_of
    from app.pipeline.views import detect_views
    views, views_method = detect_views(image, title_box,
                                       [point_of(c) for c in [*results, *suggestions]],
                                       render.scale)
    number_characteristics(results, views=views, title_box=title_box)
```

and pass `views=views, views_method=views_method, title_box=title_box` to the returned `ExtractionResult`.

`export_share.py`, `refresh_result`: add the parameter `views_out=None` and document it in the docstring ("filled with the views, views_method and title_box the rows were numbered with"). Inside the `with Image.open(...)` block, after `ink = InkMap.from_image(im)`:

```python
            from app.pipeline import title_block as tb
            from app.pipeline.numbering import point_of
            from app.pipeline.views import detect_views
            region = tb.locate_title_block(im)
            title_box = tuple(region.outer_box) if region is not None else None
            views, views_method = detect_views(
                im, title_box, [point_of(c) for c in [*rows, *suggestions]], scale)
```

Then `kept = number_characteristics(kept, views=views, title_box=title_box)`, and before the return:

```python
    if views_out is not None:
        views_out.update(views=views, views_method=views_method, title_box=title_box)
```

`campaign_build.py`: create `vo = {}`, pass `views_out=vo` to `refresh_result`, and change the `model_copy` update to `{"characteristics": rows, "suggestions": suggestions, **vo}`.

`app/batch/worker.py` `result_payload`, add:

```python
        # F1: what the UI renumbers with (state.js renumber -> numbering.js).
        "views": [list(v) for v in result.views] if result.views is not None else None,
        "views_method": result.views_method,
        "title_box": list(result.title_box) if result.title_box is not None else None,
```

`app/main.py` `/open`: extend `extras` with `"views": result.get("views"), "views_method": result.get("views_method"), "title_box": result.get("title_box")`. Use `.get`, because a `result.json` written before F1 lacks them and must open with the banded order, not a 409.

`app/eval/runner.py` `_predict_extra`: add to the returned dict, with a comment:

```python
            # Which numbering order the dumps carry (F1). pos is only a key in
            # scoring, but a dump must still say which order its numbers follow.
            "numbering": __import__("app.pipeline.numbering", fromlist=["NUMBERING"]).NUMBERING,
```

(A plain `from app.pipeline.numbering import NUMBERING` at the top of the function, next to the other imports, is preferred; use that.)

`app/review/header.py`, in `pipeline`: `"numbering": numbering.NUMBERING,` with the import beside the other pipeline imports.

- [ ] **Step 3: See the tests pass**, then run `tests/eval`, `tests/batch`, `tests/review`, `tests/test_api*.py` and the campaign tests to catch fallout. A test pinning the exact `_predict_extra` keys, header keys or payload keys must be EXTENDED, never loosened. A test that pinned a banded order on views-producing input reveals a behaviour change: report it and update it with the reason.
- [ ] **Step 4: Commit**: add the touched files, then commit "Number by views in the pipeline, export and campaign bundles", with a body saying what is stored and that old results open with the banded order.

---

### Task 6: The review UI renumbers by the rule

**Files:** Modify `app/static/js/state.js` (`state`, `setSession`, `clearSession`, `renumber` at line 168). Test: `tests/js/state.test.mjs`.

- [ ] **Step 1: Write the failing tests** (append):

```js
// F1: the UI numbers by the same rule as the pipeline when the proposal
// carries views, and keeps the banded order when it does not (pre-F1 records).
test('renumber follows the views when the session has them', () => {
  S.setSession({ session_id: 's', image_url: '', notes: null,
                 views: [[0, 0, 100, 100]], title_box: null,
                 rows: [row('br', 98, 98), row('tl', -2, -2), row('tr', 98, -2), row('bl', -2, 98)] });
  S.renumber();
  assert.deepEqual(S.state.rows.map((r) => r.id), ['tl', 'tr', 'br', 'bl']);
  assert.deepEqual(S.state.rows.map((r) => r.pos), [1, 2, 3, 4]);
});

test('without views renumber keeps the banded order', () => {
  load([row('b', 100, 0), row('a', 0, 0), row('c', 0, 200)]);
  S.renumber();
  assert.deepEqual(S.state.rows.map((r) => r.id), ['a', 'b', 'c']);
  assert.equal(S.state.views, null);
});

test('clearSession forgets the views', () => {
  S.setSession({ session_id: 's', image_url: '', notes: null, views: [[0, 0, 1, 1]],
                 title_box: [0, 0, 1, 1], rows: [] });
  S.clearSession();
  assert.equal(S.state.views, null);
  assert.equal(S.state.titleBox, null);
});
```

The file's `row(id, x, y)` helper makes `target_region = [x, y, x+10, y+10]`, so the centres are (x+5, y+5). The first test's anchors therefore sit at the view's corners (3,3), (103,103) and so on, clamped onto the edge.

- [ ] **Step 2: See them fail** (`node --test tests/js/state.test.mjs`): the order is banded, and `state.views` is undefined.

- [ ] **Step 3: Implement.** In `state.js`:
  - add `import { orderRows } from './numbering.js';`
  - in the `state` object, add `views: null, titleBox: null,` with a comment: "F1: the proposal's view boxes and title block; null = a pre-F1 record, which keeps the banded order".
  - in `setSession`: `state.views = payload.views ?? null; state.titleBox = payload.title_box ?? null;`
  - in `clearSession`: reset both to `null`.
  - replace `BAND_TOL` and the body of `renumber()` with:

```js
// F1 numbering (numbering.js, mirrored from app/pipeline/numbering.py and
// pinned by tests/test_numbering_parity.py), so the numbers a reviewer sees
// are the ones the pipeline and the export produce. In place: callers and
// listeners hold state.rows itself.
export function renumber() {
  const ordered = orderRows(state.rows, state.views, state.titleBox);
  state.rows.splice(0, state.rows.length, ...ordered);
  // Suggestions are not balloons: they keep pos 0 until confirmed, so the
  // numbers a reviewer sees are exactly the numbers that will be exported.
  let n = 0;
  state.rows.forEach((r) => (r.pos = r.suggested ? 0 : ++n));
}
```

  - grep `app/static/js` for any other use of `BAND_TOL` and remove or redirect it.

- [ ] **Step 4: See them pass**, then run `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_js_state.py tests/review -q -p no:cacheprovider`. The journal parity fuzzer must stay green, since replay ignores `pos`.
- [ ] **Step 5: Commit**: `git add app/static/js/state.js tests/js/state.test.mjs`, then commit "Renumber the review UI by the F1 rule".

---

### Task 7: Jump metrics and the agent-side measurement

**Files:** Create `app/eval/numbering_metrics.py`, `tests/test_numbering_metrics.py`. The measurement script itself lives in the git-ignored `feedback/f1/` and is NOT committed.

- [ ] **Step 1: Failing tests**:

```python
"""Long jumps and path length (F1 registration): the measure of 'consecutive
numbers jumping across the sheet'."""
import math

from app.eval.numbering_metrics import jump_stats


def test_counts_jumps_longer_than_the_fraction_of_the_diagonal():
    pts = [(0, 0), (10, 0), (100, 0), (100, 10)]        # one 90-long step
    s = jump_stats(pts, diagonal=100.0, frac=0.15)
    assert s == {"n": 4, "long_jumps": 1, "path": 110.0}


def test_fewer_than_two_points_have_no_jumps():
    assert jump_stats([(1, 1)], 100.0) == {"n": 1, "long_jumps": 0, "path": 0.0}
```

- [ ] **Step 2: See them fail; implement:**

```python
"""Numbering-order metrics for F1 (docs/plans/2026-11-29-f1-numbering-design.md §6).
Counts only: the inputs are positions, the outputs numbers."""
import math
from typing import Sequence, Tuple


def jump_stats(points: Sequence[Tuple[float, float]], diagonal: float,
               frac: float = 0.15) -> dict:
    """`points` in numbering order. A long jump is a consecutive pair more
    than `frac` of the sheet diagonal apart; `path` sums every step."""
    steps = [math.dist(a, b) for a, b in zip(points, points[1:])]
    return {"n": len(points), "long_jumps": sum(d > frac * diagonal for d in steps),
            "path": round(sum(steps), 3)}
```

- [ ] **Step 3: Pass; commit** "Add numbering jump metrics".

- [ ] **Step 4: Agent-side measurement (NOT committed).** Write `feedback/f1/measure_marks.py`. It reads every `feedback/out/*.marks.json`. Per part it:
  - takes the balloons' `leader_end` as anchor points and their recorded `pos` as the OLD order;
  - computes NEW views with `cluster_views(points, px_per_mm)`, assuming the file's units are PDF points (2.8346 per mm; check the file's own units in `app/feedback` and use what it says);
  - orders the points with `order_indices(points, ids, views, None)`;
  - computes `jump_stats` old and new, with the diagonal of the points' bounding box as the sheet proxy (the same for both orders, so the comparison is fair);
  - writes `feedback/f1/marks-measure.json`, counts only;
  - writes one SVG per part, `feedback/f1/<part>.svg`, with old and new side by side: dots, their numbers and the path polyline, and no drawing content.

Run it with `/home/clemi/mci/sindri/.venv/bin/python feedback/f1/measure_marks.py` and report the per-part old/new long jumps in your report. Commit nothing from `feedback/`.

---

### Task 8: The operator measurement CLI

**Files:** Create `numbering_check.py` (repo root, operator-only, modelled on `feedback_class_check.py`), `tests/test_numbering_check.py`.

**Behaviour:**
- **Agent refusal:** it refuses an agent session (`CLAUDECODE` set → exit 2), exactly as `feedback_class_check.py` does.
- **Arguments:**
  - `--run NAME` (repeatable; default `r5-control` and `r5-controltest`)
  - `--runs` (default `<client root>/runs`) and `--originals` (default `<client root>/corpus/originals`), with the root from `read_feedback._client_root`, as in `feedback_class_check.py`
  - `--class-check` (default `feedback/out/class-check.json`), whose `parts[*].run` names the run each feedback part was exported from
  - `--out` (default `feedback/out/numbering-check.json`)
  - `--write-run-prefix` (default empty; when set, also write renumbered dumps to `<runs>/<prefix><run>/`)
  - `--manifest-out` (default empty; when set, write a share manifest for the feedback parts plus the first three dev hashes)
- **Per dump** (each `*.pred.json` in each run, plus each feedback part's dump in its recorded run):
  1. Find the drawing in `--originals` (doc id + the PDF suffix, built as `".p" + "df"` as `feedback_class_check.py` does).
  2. Call `export_share.refresh_result(rows, pdf, scale, suggestions=..., views_out=vo)` on the stored characteristics and suggestions.
  3. NEW order = the returned rows (already numbered). OLD order = `numbering.order(<those same rows>, None, None)`. Points = `numbering.point_of`. Diagonal = the page image's diagonal from `res.render_scale` and the page rect (or the rendered size). Read it once, the same for both orders.
  4. Record, keyed by the salted id (`app.eval.anonymize.Anonymizer()(doc_id)`): `run`, `n`, `views` (count), `views_method`, `title_box` (bool), and `old`/`new` `jump_stats`.
- **`--write-run-prefix`:** for each dump, load it, set `pos` on its STORED characteristics in the new order (`numbering.order(stored, vo["views"], vo["title_box"])`), keep everything else unchanged including `RunConfig`, and save with `app.eval.dump.save_dump` into the new run dir. Claim the dir with the same helpers `_cmd_predict` uses (`check_client_dir_out` with `subdir="runs"`, then `claim_dir`), so the runner's output rules still apply.
- **Output:** a counts-only JSON `{"kind": "numbering-check", "runs": {run: {"docs": {hash: {...}}, "totals": {...}}}, "feedback": {hash: {...}}}`. No doc ids, no values. The terminal gets totals only. Exit 0 when every dump was measured, 1 when any was skipped (with the skip reason as a fixed word).

- [ ] **Step 1: Tests** (`tests/test_numbering_check.py`), all on synthetic fixtures in `tmp_path`:
  - an agent session (`monkeypatch.setenv("CLAUDECODE", "1")`) gives exit 2 and no file;
  - one synthetic dump (built like `tests/browser/test_review_ui.py` builds one, with `save_dump`) plus a copy of `tests/fixtures/sample` + the PDF suffix under its doc id in an originals dir writes the JSON with the expected keys, and every string in it passes `app.eval.digest_scan`'s word rule (reuse `_WORD`, or assert no doc id appears);
  - `--write-run-prefix` writes a dump whose only difference from the source is `pos` (compare `model_dump()` with `pos` removed);
  - a missing drawing is a skip (exit 1, word `no_drawing`).

  See them fail (`ModuleNotFoundError`).
- [ ] **Step 2: Implement** to the behaviour above, documented as `feedback_class_check.py` is.
- [ ] **Step 3: Pass; full suite; commit** "Add the operator numbering check for F1".

---

### Task 9: Registration, operator script, docs

**Files:** Create `docs/plans/2026-11-29-f1-numbering-registration.md` (committed); `feedback/f1/measure.sh` (git-ignored, NOT committed); modify `CLAUDE.md`.

- [ ] **Step 1: Registration.** Commit it BEFORE the operator runs anything. Write it from design §6: the metric (long jump > 15% of the diagonal; path length), the keep rule (1)-(4) verbatim, the agent-side numbers from Task 7 (they were seen before registration, so the doc says so, and they count as diagnostic only, not as the test), and what tuning is allowed if (1) or (3) fails (G, RINGS, the band; re-register). Commit "Register the F1 numbering measurement".

- [ ] **Step 2: Operator script** `feedback/f1/measure.sh`, modelled on `feedback/b1/price-devtest.sh`. Not committed. It:
  1. runs `"$PY" numbering_check.py --write-run-prefix f1renum- --manifest-out "$HOME/f1-manifest.json"`;
  2. for `dev:r5-control` and `test:r5-controltest`, runs `runner score` twice, on `$ROOT/runs/$run` and on `$ROOT/runs/f1renum-$run`, with the same flags `price-devtest.sh` uses (`--max-pages 1 --dpi 300 --exclude-clamped --splits ... --weights docs/eval/weights.json --gold "$ROOT/gold" --pdfs "$ROOT/corpus/originals"`). Reports go to `$ROOT/reports/f1-{base,renum}-$split.report.json`;
  3. runs `runner compare` on each pair, writing to `docs/eval/f1-identity-$split.json`;
  4. runs `"$PY" export_share.py --manifest "$HOME/f1-manifest.json" --out "$HOME/f1-renders"` for the operator's visual check;
  5. prints the totals and the compare deltas.

  Tell the operator in the report: run `bash feedback/f1/measure.sh` from the repo root in a plain terminal, look at the renders in `~/f1-renders` (feedback parts and three dev drawings), and paste the printed lines back.

- [ ] **Step 3: CLAUDE.md.** Add a §2 paragraph after the "REGION REMOVAL B2" one: F1 numbering is BUILT, not yet kept. Describe the rule in one sentence, where views come from, the parity test, that old records keep the banded order, that `pos` is only a key (the identity re-score proves it), and the pending registered measurement (`docs/plans/2026-11-29-f1-numbering-registration.md`). Commit "Record F1 numbering in CLAUDE.md".

- [ ] **Step 4: Full suite** in the foreground; report the counts.
