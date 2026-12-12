# 0014. Outer-band bubbles are placed on a ring around each part, in number order

Status: Accepted (kept by operator override); amended by [0015](0015-leader-guard-for-bubble-placement.md)
(2026-12-13: `ring-v2` guards every spot's leader; `ring-v1` remains as `--placement ring-v1`)
Date: 2026-12-07

## Context

Round-2 finding P: the client read bubbles out of number order even where the numbering
was right ("6 sits between 4 and 5", "9, 10, 12, 11"). Leaders crossed, and a bubble sat
on line work.

`place_balloons` put each bubble in the nearest blank spot to its own callout, one at a
time. Nothing tied a bubble to its neighbours, so neighbours could swap sides. The eye reads
bubbles; numbering sorts anchors.

## Decision

Placement rule `ring-v1` (`app/pipeline/ring.py`, the ring pass in `place.place_balloons`).
For each view with a stored outline ([0013](0013-numbering-per-view-along-stored-outlines.md)):
* the outer-band balloons' bubbles take their callouts' positions along the outline, pushed
  outward by the bubble's padded radius plus 7 pt;
* they are spread along it in number order with isotonic (least-squares,
  order-preserving) spacing, 2r + clearance apart;
* a spot on ink, off the page, overlapping, or inside any outline is nudged outward. If
  none works, that balloon gets the nearest-blank placement and is counted as a fallback;
* inner-band, title-block, unoutlined and tray balloons keep the nearest-blank placement,
  placed after the ring;
* each view's ring fails alone.

`PLACEMENT` is recorded in `RunConfig.extra`, the review header and `campaign.json`.
`export_share.py --placement nearest` keeps the old placement for comparison. Python only:
the UI never re-places bubbles.

## Alternatives considered

- **Repairing the nearest placement** (swap neighbours, forbid crossings) — rejected by the
  operator in favour of a clock-face ring.
- **Ring bubbles for inner callouts too**, with long leaders across the part — rejected:
  leaders over the drawing were a complaint.
- **Evenly spaced slots with an optimal ordered assignment** — rejected: callouts bunched on
  one side would get long leaders.

## Consequences

Measured (`2026-12-07-f3-ring-placement-result.md`):
* bubble hard_steps fell, dev 159 → 152 and test 122 → 111;
* the registered crossings term FAILED: dev 5 → 13, test 29 → 47, feedback 1 → 8;
* fallbacks were 19% / 33%;
* leaders over ink rose about 45%;
* leaders are 1.5–1.7× longer.

The operator kept the ring after comparing renders.

Accepted costs:
* **Ring leaders cross the part's own dimensions.** The ring sits outside the DILATED
  envelope, which already contains them.
* **New dumps differ in config (`placement`) from older ones**, so `_reusable_dump` will
  not reuse them across the change.
* **`numbering_check` renders each drawing twice** to compare placements.

Easier: the bubbles around a part read in number order, the operator's visual priority.

## Lessons

- The outline that suits numbering (the dilated envelope, which keeps a part's
  annotations with it) is the wrong place for bubbles. A follow-up ring between a part's
  ink and its dimension chains would need an outline from undilated ink, as its own
  registration.
- Two review rounds caught a spacing constant that zigzagged bunched bubbles, and spots
  allowed inside outlines, before any measurement. Without them the run would have
  measured a bug.
