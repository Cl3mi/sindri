# F1: number balloons per view, clockwise from the outside in — design

Feedback round 1, sub-project F1 (after A, F2, B1, B2). Settled with the
operator on 2026-11-28/29 in a brainstorm, one question at a time.

## 1. Why

Today `place.number_characteristics` (pipeline) and `state.js`'s `renumber()`
(review UI) both number in banded raster order: rows of 60 px top to bottom,
left to right within a row. On a sheet with several views and detail views off
the grid this jumps across the page — top-left, then bottom-right, then
top-right — which the client finds hard to follow and which lets values be
missed. The client asked for "clockwise per view, then the next view"; the
operator added: start top-left, spiral clockwise from the outside in like a
snail, and readability for the human reviewer beats the rule.

`pos` is only a KEY in scoring (`matching.py` pairs on anchor centres), so a
reordering moves no metric; F1 needs no pricing, only the identity check in §6.

## 2. Decisions (operator)

| Question | Decision |
| --- | --- |
| Hierarchy | **View → spiral.** Parts (several inspected articles per sheet) are not modelled; an uninspected second article is removed with B2. |
| UI order | **Views stored in the proposal, rule mirrored** in Python and JS, pinned by a parity test. The UI renumbers live by the same rule. |
| Sort point | **Anchor centre** (`target_region`), as today: bubble drags never renumber, and the pipeline can number before it places. |
| View detection | **Both, now:** ink islands primary, callout clusters as fallback. |
| Title-block rows | Their own group, numbered **last**, banded inside. |
| Records from before F1 | No views stored → today's banded order exactly, so an old review never renumbers. |

## 3. The ordering rule — `order(rows, views, title_box)`

Pure, in `app/pipeline/numbering.py` and `app/static/js/numbering.js`.
Suggestions stay in the list and keep `pos 0`; numbering skips them as today.

1. **No views** (`views is None`): banded order, unchanged (band 60 px on the
   anchor centre's y, then x).
2. **Groups.** A row whose anchor centre lies in `title_box` goes to the
   title-block group. Every other row goes to the SMALLEST view box containing
   its anchor centre; if none contains it, to the NEAREST box (point-to-box
   distance; ties → smaller box, then lower index).
3. **Order the views** in reading order of their boxes: band on the box's top
   edge with a band of 10% of the views' own vertical extent (lowest bottom
   minus highest top), then by left edge — the views alone define it, so the
   JS side needs no page size. The title-block group comes after every view.
4. **Spiral within a view.** For anchor centre p and view box V, normalise
   `u = (p − centre(V)) / halfsize(V)`, clamped to [−1, 1]².
   * `s = max(|uₓ|, |u_y|)`; ring = `min(RINGS − 1, floor((1 − s) * RINGS))`
     with `RINGS = 3`; ring 0 (outer) first.
   * Within a ring, the clockwise **perimeter parameter** t ∈ [0, 8) from the
     top-left corner: project u onto the unit square (`u / s`; t = 0 when
     s = 0), then top edge (y = −1) `t = x + 1`, right edge (x = 1)
     `t = 2 + (y + 1)`, bottom edge (y = 1) `t = 4 + (1 − x)`, left edge
     (x = −1) `t = 6 + (1 − y)`. A point on a corner takes the earlier edge.
   * Tie-break: anchor-centre y, then x, then id.
5. **Title-block group:** banded order inside it.

**Determinism across languages.** Only `+ − × ÷`, `floor`, `min`, `max`, `abs`
and comparisons, which are IEEE-exact in CPython and V8; no `atan2`/`sqrt`
(point-to-box distance compares SQUARED distances). Floats from JSON are the
same doubles on both sides.

`RINGS = 3`, the 10% band and the nearest-box rule are starting values; §6's
measurement may tune them before they are frozen.

## 4. Finding the views — `app/pipeline/views.py` (Python only)

Called in `extract.py` where the page image, ink and `tb.locate_title_block`'s
region already exist, before `number_characteristics`.

**A. Ink islands (primary).**
1. Binary ink of the page, downsampled to ~1 mm cells (any ink in a cell →
   ink, as `InkMap` does).
2. Strip the sheet frame: clear every cell row/column whose ink run spans
   ≥ 80% of the page width/height, and everything outside the outermost such
   lines.
3. Strip the title block: clear `tb_region.outer_box`, padded by 2 mm.
4. Dilate by a whitespace gap `G = 6 mm`, so extension and leader lines inside
   a view join it and views separated by blank paper stay apart.
5. Label 4-connected components by flood fill (no scipy in the environment);
   drop components below a minimum area (start 100 mm²). Each component's
   bounding box (undilated extent, in page pixels) is a view.
6. **Unusable** if it yields no view, or fewer than half the anchors fall in
   some view box → fallback B.

**B. Callout clusters (fallback).** Single-linkage clustering of anchor
centres with a 25 mm threshold; each cluster's box, padded by 5 mm, is a view.
Used when A raises or is unusable. Never raises: on failure, `views = None`
(banded order).

**Stored on the result:** `ExtractionResult.views: Optional[List[box]] = None`
(None = not measured, never a lying `[]`), `views_method: Optional[str]`
(`"ink"` / `"clusters"`), `title_box: Optional[box]`. `SCHEMA_VERSION` stays 1;
old dumps load with None. `RunConfig.extra["numbering"] = "views-spiral-v1"`.

**Other renumbering caller** — the campaign builder's `refresh_result`
(`export_share.py`) calls the same `detect_views` + `order`; it has the page
image and ink. `main.py` only places the single read-region balloon, and the
UI renumbers it.

The review header's `numbering` names the code's rule, while a drawing's stored
`views` may be None (detection failed, or a pre-F1 bundle) and is then numbered
banded.

## 5. Review UI

* The session payload (`/open`, restore) and the server-held proposal carry
  `views`, `views_method` and `title_box`; `setSession` stores
  `state.views` / `state.titleBox`, `clearSession` resets them.
* `renumber()` sorts with `orderRows(state.rows, state.views, state.titleBox)`
  from `numbering.js`; numbering skips suggestions as today. It runs after
  every add, delete, anchor move and confirmation, as now.
* Replay ignores `pos`, so journal, replay and seal are untouched; the export
  renders the sealed rows' numbers, computed by the same rule.

**Parity test:** `tests/js/fuzz_numbering.mjs` (seeded) emits cases — random
rows, views, title box, including points exactly on ring/band/edge
boundaries, outside every view, overlapping views, empty views list vs None —
with its order; `tests/test_numbering_parity.py` runs Python's `order` on the
same inputs and requires identical orders. Skips without node.

## 6. Measurement and keep rule

Registered before the first run in
`docs/plans/2026-11-29-f1-numbering-registration.md`.

* **Metric:** a *long jump* is a consecutive pair of numbered balloons whose
  anchor centres are more than **15% of the sheet diagonal** apart; *path
  length* is the sum of consecutive distances. Old (banded) vs new, same rows.
* **Agent side (no PDFs):** the four feedback drawings' `feedback/out/*.marks.json`
  (our exported balloons' leader ends ≈ anchors), cluster method; counts and
  dot-and-path plots (no drawing content) in the git-ignored `feedback/f1/`.
* **Operator side:** one script in a git-ignored folder in the repo, on the
  stored dev and test dumps plus the four feedback drawings, with real ink.
  Writes a counts-only JSON (salted doc id → balloons, views, `views_method`,
  long jumps and path length old/new, frame-strip and title-block hits) for
  the agent, and ballooned renders with the new numbering on the clean
  drawing (four feedback, three dev) for the OPERATOR only.

**Keep if all hold:** (1) long jumps fall in aggregate on dev AND test, and on
each feedback drawing; (2) ink views usable on ≥ 80% of drawings (otherwise
the fallback is the real rule and the result says so); (3) the operator's
visual check of the renders passes; (4) **identity:** stored runs renumbered
with the new rule and re-scored are identical on every digest aggregate.
If (1) or (3) fails, tune G, `RINGS` or the band and re-register before
freezing.

## 7. Testing

TDD; every new test shown to fail first. Synthetic values only.

* Python: `numbering.order` (perimeter parameter incl. corners, rings, view
  reading order, smallest-containing and nearest-box assignment, title block
  last, None → banded, tie-breaks); `views.detect_views` on synthetic rasters
  (two separated views; a frame; a title block; a bridging line; an empty page
  → clusters; a failure → None); `number_characteristics` / `extract` /
  `refresh_result` storing and using views; old dumps load with None.
* JS: `tests/js/numbering.test.mjs`, `renumber()` in `state.test.mjs` with
  views and with `null`; the parity fuzzer.
* Optional browser test (skips without Chromium): a balloon added inside a
  view takes its spiral position.

## 8. Out of scope

Reviewer-marked parts; anchoring on the dimension rather than its multiplier
and bubble placement (F3); numbering order on later pages (single-sheet scope).
