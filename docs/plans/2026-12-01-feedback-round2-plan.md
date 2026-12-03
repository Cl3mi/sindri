# Feedback round 2 — diagnosis and plan (2026-12-01)

The operator checked the F1.2 renders of 11 drawings: the four feedback parts,
dev picks and the drawings whose view count changed. The full notes name
client drawings, so they live in the git-ignored `feedback/ROUND2.md`. This
doc is the agent's diagnosis and the order of work.

**One fact frames everything:** those renders came from STORED dumps
(`refresh_result`). Detection, reads and every balloon's anchor are as they
were predicted months ago; only numbering (F1/F1.2) and bubble placement were
recomputed. So:
- **Missed values (the largest category) cannot change in a re-render.** They
  need a detection change and a new GPU `predict` run.
- **Numbering, placement, the coordinate fix and table/duplicate drops** can
  all be checked by re-rendering the same stored dumps, with no GPU.

## 1. What the operator saw, grouped by cause

| tag | symptom (instances) | cause (diagnosed) | fix | sub-project |
| --- | --- | --- | --- | --- |
| **D** | ~100+ values missed across 9 drawings; 4 whole parts missed with nothing detected; half a part missed | **Leading hypothesis:** the detect pass generates at most 1024 tokens per tile. A dense tile's JSON array is cut off, and `parse_detections` then returns `[]` for the WHOLE tile (no closing `]`, or `rfind("]")` lands inside an item, so `json.loads` fails). That loses whole regions, which matches "part missed completely". Remaining misses are the known detector-weights limit (CLAUDE.md §2, Rung 3). | (a) Salvage every complete item from a truncated array. (b) Count truncations per drawing (telemetry). (c) Raise the detect cap, or split tiles whose output was truncated. Then one GPU predict run on dev + test. | **D1** |
| **C** | One drawing: every balloon shifted the same way into whitespace, so it is "unusable" (the values themselves are right) | `ballooned_pdf.render_ballooned_pdf` maps pixel → point as `x/scale` and draws on the page. It ignores the page origin (`rect.x0/y0`) and rotation, while PyMuPDF draws in UNROTATED page coordinates (`page.derotation_matrix`). A rotated page, or one with an offset crop box, shifts every balloon. That drawing is multi-sheet and out of scoring scope, which is why no score ever saw it. | Map through the visible rect origin and `derotation_matrix`. Test on synthetic rotated and offset pages. Audit every other pixel → PDF mapping (exports, campaign, grading mm). | **F2b** (bug, first) |
| **X** | Balloons inside ruled tables (a parts/material table, a table at top-left with 7 balloons) and on notes or text (4 drawings) | Only the title block is masked before detection. Other ruled tables are read as callouts. Notes are `nondim_kind`-flagged, not dropped. | A drop rule for detections inside a ruled table: a grid of plain cells, found with `boxes.find_plain_rectangles` and cell clustering. Priced on stored dumps (`score --class-check` style, CPU), with the registered precision-first keep rule. Notes: re-price a note drop under B1's keep rule. | **B3** |
| **U** | Two or three balloons on one value (5 instances in one drawing) | Overlapping detect tiles return the same callout with slightly different boxes. `contained_duplicate` only catches one box inside another. | A drop rule: high overlap (IoU or shared area) AND the same parsed nominal → keep the more confident box. Priced the same way. | **B3** |
| **N** | Parts interleaved in numbering: four parts in a row sharing one order; a separate part's balloons numbered with its neighbour; big jumps over a whole sheet | (1) **Satellite folding by anchor COUNT:** a real part with 1-2 detected balloons (because detection missed the rest) is folded into its neighbour. (2) **Assignment by bounding BOX:** an L-shaped island's box covers its neighbour, so "smallest containing box" picks the wrong part. (3) Parts drawn close together merge through the 6 mm dilation. | Decide part vs satellite by the island's GEOMETRY (ink area / extent), not by how many balloons it holds. Assign each anchor by island MEMBERSHIP (label at the anchor cell, else the nearest labelled cell) in Python, store it per row (`view` index), and let JS use the stored index, falling back to boxes only for rows added in the UI. Tune the merge gap per page scale. | **F1.3** |
| **N/P** | Spiral out of order inside a part: "7, 8, 10, 11, 9", "…31, 34, 32, 33", "25 → 26 → 36", "13 between 6 and 7", "4 before 3" | Convex-hull layers put points near a CONCAVE edge, or just inside the hull, into a later layer, so they are visited after the whole outer loop. Where the eye sees one loop, the rule sees two. | Layer by distance to the part's OUTLINE (the island's own boundary), not to the convex hull of the balloons. Or widen the tolerance with a concave hull (alpha shape). Pick by a registered metric (§3) on stored dumps. | **F1.3** |
| **P** | Bubble order disagrees with number order although the anchors are in order: "6 sits between 4 and 5", "reads 9, 10, 12, 11", "19, 21, 20"; leaders cross; a bubble over lines, unreadable; a leader pointing at a line | `place_balloons` puts each bubble in the NEAREST blank space (up to 120 pt) on its own, in number order, so neighbouring bubbles can swap sides and leaders cross. The eye reads BUBBLES, while numbering sorts ANCHORS. | **Order-preserving placement:** around each part, place bubbles on its outside in the same angular order as the numbers, and refuse spots that cross another leader or sit on line work. Then the bubble ring reads in number order. | **F3** |

## 2. Order of work

1. **F2b — coordinate fix** (small, TDD with synthetic rotated/offset PDFs, no GPU). It turns an unusable drawing into a usable one, and the same bug can hit any rotated sheet.
2. **D1 — detection truncation** (code + telemetry now, TDD on synthetic truncated JSON). Then ONE GPU predict run on dev + test (`r6-*`), registered beforehand:
   - **target:** `missed` falls on dev and test against the r5 controls;
   - **damage counters:** `escaped_error` and delivered precision must hold, because the client ranks precision over recall;
   - **telemetry:** how many tiles were truncated before and after;
   - **checklist:** the operator's per-drawing missing counts (`feedback/ROUND2.md`).
3. **B3 — table and duplicate drops** (CPU pricing on stored dumps, registered, B1-style keep rule). It applies to the new D1 dumps too.
4. **F1.3 — numbering** (geometry-based parts, membership assignment stored per row, outline layers). Re-render from stored dumps.
   - **Operator, 2026-12-03, on the 11-drawing re-balloon (`reballoon-2026-12`):** the
     spirals are fine, but some are too TIGHT: the loop closes so that the LAST balloon
     of a part sits right next to the FIRST ones, which reads as a jump back to the
     start. Wanted: a wider spiral, so the end lands away from the beginning. A
     candidate metric: the distance from the last balloon of a view to its first k
     balloons, against the view's size.
5. **F3 — order-preserving placement.** Re-render.

Steps 3-5 are measured on whatever dumps are newest. After D1's run that means the `r6-*` dumps, so the operator's next visual check sees the new detections numbered and placed by the new rules together.

## 3. Measurement additions

- `numbering_check` gains **bubble-order agreement**: the fraction of consecutive balloon pairs whose BUBBLES are also nearest neighbours in reading direction, measured on placed bubbles, not anchors. It catches "9, 10, 12, 11" even when the anchor order is right.
- It also gains **leader crossings** per drawing, a count.
- `rank_stats` stays and is computed on bubbles as well as anchors.
- D1 adds `detect_truncated_tiles` per drawing to the run telemetry. Counts only.

## 4. F1.2 status

The F1.2 branch (`feature/f12-numbering`) is built and reviewed. The operator's verdict on its renders was "the logic worked great". The printed counts from `feedback/f12/measure.sh` (hard_steps and long jumps banded/v1/v2, identity, view_count_changed) are still needed to complete its registration before merging it.
