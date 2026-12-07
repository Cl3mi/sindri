# F3 — bubbles on a ring around each part, in number order: design and registration (2026-12-07)

Round-2 finding **P** (`2026-12-01-feedback-round2-plan.md` §1 and §3). Brainstormed with the
operator on 2026-12-07, after F1.3b shipped `views-spiral-v4`
(`2026-12-07-f1.3b-outline-spiral-result.md`). Written before any operator run.

## 1. The fault

The client read the bubbles out of number order where the anchors were in order ("6 sits
between 4 and 5", "reads 9, 10, 12, 11", "19, 21, 20"). Leaders crossed, a bubble sat on
line work, and a leader pointed at a line.

`place.place_balloons` puts each bubble in the nearest blank spot to its own callout (up
to `reach_pt` = 120 pt), one balloon at a time in number order. Nothing ties a bubble's
position to its neighbours', so two neighbours can swap sides and their leaders cross.
The eye reads BUBBLES, while numbering sorts ANCHORS.

Operator decisions:
* bubbles go on a **ring around each part**, clockwise in number order, like a clock face;
* a callout **inside** a part (an inner band) keeps a nearby blank spot inside the part,
  as today;
* the ring is built by **projecting and spacing** (approach A). Evenly spaced slots with
  an optimal assignment (B) were rejected: bunched callouts would get long leaders.

## 2. The rule `ring-v1` (Python only)

The review UI never re-places a bubble: it keeps each row's `balloon_xy`. So placement
needs no JS mirror.

For each view WITH a usable outline (`ExtractionResult.view_outlines`, F1.3b), over its
CONFIRMED balloons, assigned to views exactly as numbering assigns them (v2's box rule):

1. **Outer band.** v4's band 0 (`numbering._outline_bands` on the view's confirmed
   anchor points), the same peeling numbering uses. For each balloon:
   * its nearest outline segment and point (`numbering._contour_pos`);
   * the segment's outward normal;
   * its **ring point**: the outline point pushed outward by r + `RING_GAP_PT`, where r
     is the bubble's padded radius;
   * its **arc position** s: the arc length of that outline point from the outline's
     start vertex, measured clockwise.
2. **Spacing in number order.**
   * The outer-band balloons, in number order (that is their contour order, clockwise
     from band 0's first balloon), get new arc positions x_i.
   * The x_i minimise Σ(x_i − s_i)², subject to x_{i+1} − x_i ≥ d, with d = 2r +
     clearance.
   * Solved exactly by isotonic regression on y_i = s_i − i·d (pool adjacent
     violators), then x_i = y_i + i·d.
   * The chain is opened at band 0's first balloon. Pooling can still pull x_0 below
     s_0 and nothing bounds the chain's span, so a late bubble's spread position can
     reach round onto the first ones; the clearance check in step 3 catches it (it is
     nudged out, or counted as a ring fallback), so nothing overlaps.
   * Each x_i maps back to the outline point at that arc length, pushed outward along
     its segment's normal by r + `RING_GAP_PT`.

   Order along the ring therefore equals number order, and leaders run roughly straight
   out from their callouts.
3. **Validity.** A ring bubble must sit on the page, contain no ink, and clear every
   callout and already-placed bubble (`InkMap.inside_page`, `ink_in`, `_is_clear`, as
   today).
   * If its spot fails, it is pushed further out along the same normal, in steps of r/2,
     up to `reach_pt` from the outline point.
   * If no step passes, that balloon is placed by today's `_find_whitespace` and counted
     as a **ring fallback**.
4. **Unchanged placement, in a second pass after every ring bubble is placed:**
   * inner-band balloons;
   * balloons of views without an outline (pre-v4 records, cluster views);
   * title-block balloons;
   * balloons whose ring placement fell back.

   They use today's nearest-blank search, which already avoids placed bubbles. Tray
   suggestions keep their own pass after the confirmed rows, as today.
5. **Unchanged:**
   * leaders stay straight lines from bubble to callout, drawn by the existing renderer;
   * bubble style;
   * every output field: the result is `balloon_xy`.

   `PLACEMENT = "ring-v1"` sits beside `NUMBERING` and is recorded in `RunConfig.extra`
   for provenance.
6. **Never fatal.** Any failure in the ring pass for a view places that view's balloons
   by today's rule.

Constants, fixed by this registration:
* `RING_GAP_PT` = 7 pt (today's `lead_px`: half of `gap_pt` 14);
* clearance = today's `clearance_pt` (3 pt);
* nudge step r/2;
* reach = `reach_pt` (120 pt).

## 3. Where it runs

`place_balloons(chars, ..., views=None, title_box=None, outlines=None)`. The ring pass
runs only when it is given views and outlines; without them, placement is exactly
today's. `extract.py` passes the views, title box and outlines it already numbers with,
and so does `export_share.refresh_result` (default `rule="v4"`). `rule="v2"` and
`"banded"` pass no outlines, so they keep today's placement. A measurement-only switch
`placement="nearest"` keeps today's placement even with outlines, for the comparison.

## 4. What is compared (operator run)

The SAME v4 numbering is placed by **nearest** (today) and by **ring**. Only bubble
positions differ. The runs are dev `r6-d1`, test `r5-controltest` and the 4 feedback
drawings, through `feedback/f15/measure.sh`. Renders go to `~/f15-renders/{nearest,ring}`.
No identity re-score: `balloon_xy` never reaches scoring.

`numbering_check` metrics on PLACED bubbles, per placement:
* `leader_crossings`: pairs of leader segments that cross, per drawing;
* bubble `hard_steps`: `rank_stats` on the bubble centres in number order;
* `bubbles_on_ink`: bubble circles containing ink;
* `leader_mean_mm`: mean leader length, bubble centre to callout centre, in mm;
* `ring_bubbles` and `ring_fallback`, for the ring placement.

## 5. Keep rule (binding)

**Keep ring iff:**
1. `leader_crossings` ring < nearest summed on dev AND on test, and on at least 3 of the 4
   feedback drawings (or on every feedback drawing where either placement has a crossing,
   if fewer than 4 do);
2. bubble `hard_steps` ring < nearest on dev AND on test;
3. `bubbles_on_ink` ring ≤ nearest on each split;
4. `leader_mean_mm` ring ≤ 2.0 × nearest on each split;
5. the operator's visual check of the ring renders against the nearest renders passes.

Sums are over the measured documents; skipped dumps are reported by count.

## 6. Expectation, stated so it can be wrong

* `leader_crossings` falls sharply.
* Bubble `hard_steps` falls by more than F1.3b's anchor-order change did.
* Leaders grow 30–80% longer.
* `ring_fallback` stays under 15% of outer-band balloons. The risk is crowded sheets,
  where neighbouring parts' rings collide or run off the sheet, and term 3 or the
  visual check catches it.

## 7. Out of scope

* Numbering (F1.3b, shipped).
* Bubble style (F2).
* Re-placing bubbles in the review UI.
* Curved or elbowed leaders.
