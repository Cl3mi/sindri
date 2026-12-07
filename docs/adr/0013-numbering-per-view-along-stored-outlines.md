# 0013. Balloons are numbered per view, inside a view along its stored ink outline, mirrored in JS and Python

Status: Accepted (v4 kept by operator override)
Date: 2026-12-07

## Context

The client's feedback (rounds 1 and 2) said our numbering was impossible to follow:
* one order ran across a whole sheet;
* separate parts shared numbers;
* inside a part the order skipped around ("7, 8, 10, 11, 9");
* some parts ended right beside their first balloon.

The client numbers PER PART, clockwise, outside-in. The review UI renumbers live on every
edit, so whatever rule the pipeline uses must run identically in the browser, which has no
ink, only what the record carries.

The rule evolved in measured steps, each registered before the operator's run:
* **F1 (`views-spiral-v1`, kept):** views from ink islands, clockwise per view. Long jumps
  dev 202 → 93.
* **F1.2 (`v2`, kept):** hull-peeled layers, satellite folding, grid-line barriers.
  hard_steps dev 160 → 152, test 121 → 103.
* **F1.3a (`v3`, NOT kept):** parts by ink area plus per-row island membership. hard_steps
  rose to 154 / 108: ink demoted small detail views.
* **F1.3b (`v4`):** the within-part order follows the view's outline and spirals inward.
  `closes_on_start` dev 5 → 0, feedback 3 → 0, hard_steps dev 153 → 141. But test rose
  103 → 109, failing two registered terms. The operator kept it after the visual check.

## Decision

* Views come from v2's detection: ink islands, satellite folding, the cluster fallback.
* Each ink view's island outline is traced once (dilated envelope, ≤ 64 vertices, whole
  pixels, clockwise) and stored as `ExtractionResult.view_outlines`, aligned with
  `views`.
* Inside a view with an outline, balloons are peeled into depth bands from the outline.
  Each band is read clockwise along the outline, and each later band starts where the
  previous one ended (`numbering.py` `_outline_order`, rule `views-spiral-v4`).
* Without an outline (every pre-v4 record, cluster views) the view keeps v2's hull layers.
* `numbering.js` mirrors it line for line, pinned by a seeded parity fuzzer that includes
  malformed outlines.
* The UI numbers confirmed rows only; suggestions follow with pos 0.

## Alternatives considered

- **Parts by ink area and per-row membership (F1.3a)** — measured worse. It also needs a
  per-row field that goes stale when an anchor moves.
- **Per-row depth/position keys stored at extraction** — rejected at design for the same
  staleness: moved and added rows would need special handling.
- **A concave hull of the balloon anchors (no ink)** — rejected: missed detections dent it,
  and it needs a tuned radius.
- **Shipping only what passed the registration** — the operator overrode the failed test
  terms after looking at the renders (`2026-12-07-f1.3b-outline-spiral-result.md`).

## Consequences

Easier: the order follows the drawing, a part ends inside, and the UI, export and pipeline
agree by construction.

Accepted costs:
* **A second numbering implementation in JS** with one `sqrt` (correctly rounded under IEEE
  754). Parity rests on the fuzzer, as replay's does ([0004](0004-replay-implemented-twice-in-js-and-python.md)).
* **Bigger records:** every new record carries polygons, and every dump differs in config
  (`numbering`) from older ones.
* **A known weak case:** test `69872454`, where the outer band reads along an envelope
  that bulges round far-out dimension chains.
* **`pos` never reaches scoring on dev/test** (identity and pos-reversed re-scores are both
  Δ 0.0), so numbering is judged by `numbering_check` and the operator's eyes, not by
  review cost.
* **F1.3a's plumbing stays dormant:** `Characteristic.view`, `order_indices(membership=)`,
  `refresh_result(rule="v3")`.
* **Measured rules stay selectable:** `refresh_result(rule="banded")` reproduces pre-F1
  numbering, which `feedback_class_check` needs to match the client's crossed balloons by
  number.

## Lessons

- A readability rule's registered counters can disagree with the person reading. Both F1.3b
  and F3 were kept by operator override; the failed terms are recorded with the decision.
- A derived per-row field (F1.3a's `view`) is a liability: anything that moves the row must
  invalidate it. Store geometry per VIEW instead.
