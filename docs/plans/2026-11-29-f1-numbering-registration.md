# F1 numbering — registration (before the operator measurement)

Registered 2026-11-29, before the operator runs `numbering_check.py` or any
re-score. Design `docs/plans/2026-11-29-f1-numbering-design.md` §6; plan
`docs/plans/2026-11-29-f1-numbering-plan.md` Task 9. Counts only.

The rule is BUILT (`app/pipeline/numbering.py`, `views.py`, the JS mirror, the
review UI). It is NOT kept: this document is the test that decides.

## 1. Metric

A **long jump** is a consecutive pair of numbered balloons whose anchor
centres are more than **15% of the sheet diagonal** apart (`jump_stats`,
`app/eval/numbering_metrics.py`). **Path length** is the sum of consecutive
distances. OLD = the banded raster order every record before F1 carries
(`numbering.order(rows, None, None)`); NEW = the rule with the views the
pipeline finds. Same rows, same diagonal (the page's, from the dump's
`page_rect` and scale) for both orders.

## 2. Keep rule (design §6, verbatim)

**Keep if all hold:** (1) long jumps fall in aggregate on dev AND test, and on
each feedback drawing; (2) ink views usable on ≥ 80% of drawings (otherwise
the fallback is the real rule and the result says so); (3) the operator's
visual check of the renders passes; (4) **identity:** stored runs renumbered
with the new rule and re-scored are identical on every digest aggregate.
If (1) or (3) fails, tune G, `RINGS` or the band and re-register before
freezing.

Reading of the terms, fixed now so the result cannot move them:

* "In aggregate" is the sum of long jumps over the documents of the split
  that were measured, old vs new, from `numbering-check.json` `totals`.
  "Ink views usable" is `views_method == "ink"`, counted as `totals.ink` over
  `totals.docs`, per run.
* (4) is `runner compare` of the base report against the renumbered report
  for dev and test. `pos` is a sort key AND a matching tie-break
  (`score.py` `Cand(key=c.pos)`; `matching.py` sorts on cost, pred key, gold
  key, distance), so a document where cost ties (for example unlocated gold
  paired by value alone, cost 0.0) goes to the lowest `pos`: a few pairings
  can move for a reason that is not F1. The control is a third run per
  split, `f1rev-<run>`: the same dumps with `pos` reversed (N..1), compared
  the same way into `docs/eval/f1-reversal-{dev,test}.json`. **Term (4) holds
  if the documents whose per-document numbers differ under the F1
  renumbering are a subset of those that also differ under the reversed
  control**, i.e. any delta is the documented tie-break and not something
  that reads `pos` as an order. Identical aggregates under both is the clean
  pass; a delta in a document the reversal leaves untouched fails (4).
* A skipped dump (`no_drawing`, `scale_mismatch`, `refresh_failed`) is
  reported by count and is not silently dropped from the denominators.

## 3. What tuning is allowed

If (1) or (3) fails: `GAP_MM` (the ink-island gap), `RINGS` (rings per
view), `VIEW_BAND_FRAC` (the view band) and the fallback's `CLUSTER_MM` /
`CLUSTER_PAD_MM` may be tuned, nothing else, and the change
is re-registered here BEFORE it is measured again. A tuned rule is judged on
the same keep rule; numbers seen while tuning do not count as the result.

## 4. Agent-side numbers (diagnostic only, seen before registration)

**These were seen before this registration was written, so they are
diagnostic only and are NOT the test.** They come from the four feedback
drawings' marks files (our exported balloons' leader ends as anchors, in PDF
points; OLD = the recorded numbering, which is the banded order; NEW =
`cluster_views` at 72/25.4 px per mm, no ink, no title block), the diagonal
being the bounding box of the points, the same for both orders. Parts are
labelled by file order, not by name.

| part | n | views | long jumps old → new | path old → new |
|---|---|---|---|---|
| p1 | 56 | 33 | 17 → 9 | 18581 → 13060 |
| p2 | 27 | 20 | 16 → 10 | 10422 → 7567 |
| p3 | 19 | 11 | 9 → 7 | 4902 → 3714 |
| p4 | 70 | 44 | 23 → 8 | 30875 → 16021 |

Long jumps fall on all four and path length falls by 30%, 27%, 24% and 48%.
The fallback also fragments: it produced 0.58 to 0.74 clusters per balloon on
these four parts (33/56, 20/27, 11/19, 44/70), i.e. near-singleton clusters
that cut a drawing into pieces instead of finding views. `CLUSTER_MM` is NOT
changed now: tuning it on the feedback drawings would select on the data the
keep rule reads. If the fallback turns out to serve many drawings
(`totals.methods`, `views_per_balloon` in `numbering-check.json`), that is
what (2) and the tuning clause are for.

This says the cluster fallback orders more locally than banding; it does not
say anything about ink views, the title-block rule or the visual check, which
need the drawings, and it is not evidence for (1) on dev or test.

## 5. Deviations from the design

Design §6 lists frame-strip and title-block hits among the counts. Title-block
presence is reported (`title_box`); frame-strip hits are NOT, because
`refresh_result`'s `views_out` does not expose them. A skipped dump is counted
(`skipped`, and `copied_unchanged` in the renumbered twins).

## 6. How it is measured

`feedback/f1/measure.sh` (git-ignored, operator, plain terminal, repo root):
`numbering_check.py --write-run-prefix f1renum-` on `r5-control` and
`r5-controltest` plus the four feedback parts (the run each was exported from
is read from `feedback/out/class-check.json`); a base and a renumbered
`runner score` per split with the scope flags every earlier arm used
(`--max-pages 1 --dpi 300 --exclude-clamped`, frozen splits, shipped weights);
`runner compare` per split into `docs/eval/f1-identity-{dev,test}.json`, and
the same for the reversed control into `docs/eval/f1-reversal-{dev,test}.json`; and
`export_share.py` renders of the four feedback parts and three dev drawings
into `~/f1-renders` for the visual check (3). The counts-only
`feedback/out/numbering-check.json` is what the agent reads; the renders and
the manifest stay outside the repo.

## 7. Result (operator run, 2026-11-29) — KEPT

Measured by `feedback/f1/measure.sh` on current code; counts from
`feedback/out/numbering-check.json` and the committed digests
`docs/eval/f1-{identity,reversal}-{dev,test}.json`.

| term | outcome |
| --- | --- |
| (1) long jumps fall | **pass.** dev 202 → 93 (20 dumps, 598 balloons), test 116 → 64 (19 dumps, 459), each feedback drawing 14 → 5, 8 → 4, 9 → 4, 23 → 9 |
| (2) ink views usable ≥ 80% | **pass.** ink on 20 of 20 and 19 of 19; the cluster fallback never ran |
| (3) operator's visual check | **much better, not yet good enough** (operator, see below) |
| (4) identity | **clean pass.** renumbered and pos-reversed runs re-score identically on every document, dev and test (mean delta 0.0, all per-doc deltas 0.0) |

Kept by the operator on that basis (2026-11-29): an unambiguous improvement
on the banded order, with the remaining faults handed to F1.2.

**The operator's verdict on the renders, and the diagnosis it leads to:**

* Part recognition "helped a lot", but within a part some numbers break out
  of the spiral. `views_per_balloon` is 0.49 (dev) / 0.60 (test): about three
  balloons per "view", so isolated notes, floating frames and detached
  callouts become views of their own, numbered in reading order between the
  real parts. F1.2: fold small islands into their nearest part.
* Missed values shift the spiral (one feedback drawing: a view whose right
  side has no balloons; 20 at top middle, 21 bottom left). Rings are bands of
  the view BOX, so an unballooned region moves the box centre and splits
  neighbours into different rings. F1.2: layers from the balloons
  themselves (convex-hull peeling), each starting top-left, clockwise.
* A drawing whose parts sit in a 2x3 table grid is "really bad": internal
  grid lines join every part into one island. F1.2: long straight lines
  anywhere on the sheet act as barriers between islands. (That drawing is
  probably the multi-sheet one scoring excludes; the render picks should
  skip out-of-scope drawings.)
* The long-jump metric does not see the operator's complaint, which is about
  searching past many balloons on a short step. F1.2 registers a
  next-balloon rank (how many other balloons are closer to n than n+1).
