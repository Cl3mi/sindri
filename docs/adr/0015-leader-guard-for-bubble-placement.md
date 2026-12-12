# 0015. Every bubble spot passes a leader guard (ring-v2)

Status: Accepted (kept by operator override)
Date: 2026-12-13

## Context

[0014](0014-ring-placement-of-outer-band-bubbles.md)'s `ring-v1` put the outer band's
bubbles in number order on a ring, but nothing checked a candidate spot against the leaders
already drawn or the callouts in its way, and its reach was measured from the ring point.
Measured: leader crossings dev 5 → 13, test 29 → 47, feedback 1 → 8, and leaders up to half a
page long. The operator, on the round-2 renders: leaders over values "must be prevented",
and the ring is preferred only if its leaders are fixed.

## Decision

Placement rule `ring-v2` (`app/pipeline/leaders.py`, `place.place_balloons`; design
`docs/plans/2026-12-12-f3.1-clean-leaders-design.md`). A bubble spot, ring or nearest-blank,
is accepted only if the leader the export DRAWS (bubble rim to 2.5 pt outside the callout,
`ballooned_pdf._leader_segment`, pinned by a test):
* meets no other callout box (grown by 2.5 pt) and no other bubble;
* properly crosses no placed leader;
* is at most 120 pt long, measured from its own callout;
and no placed leader runs through the new bubble. The ring pass runs first with the guard,
then every other row in number order through the guarded nearest-blank search. The last
resort is one of eight spots hugging the callout, counted as `forced`. Tray suggestions are
placed after, with the confirmed rows as `prior`. An exception in the guard re-places the
drawing by `ring-v1` (`v2_failed`). `PLACEMENT = "ring-v2"`; `--placement ring-v1 | nearest`
reproduce the earlier rules exactly.

## Alternatives considered

- **Repairing ring-v1 after the fact** (swap crossing pairs) — rejected: a swap can create new
  crossings and does not bound leader length.
- **Counting only callout boxes as values** — the registration did; the plan also counts
  other bubbles' numbers, after the operator's "should not cross over numbers".
- **A cluster rule for overlapping callouts** — deferred to the operator; see Consequences.

## Consequences

Measured (`docs/plans/2026-12-13-f3.1-clean-leaders-result.md`):
* crossings 1 / 2 / 0 (dev / test / feedback), leaders over callouts 0, far leaders 0;
* the registered ordering term FAILED: bubble hard_steps 160 / 124 against nearest's
  159 / 122 (ring-v1: 152 / 111), because rejected ring spots fall back to the nearest search;
* forced 2.3% / 9.2% / 1.7%; on test 29 of 42 are callouts overlapped by a neighbour;
* bubbles on ink 10 / 32 (from hugs allowed on line work).

The operator kept ring-v2 after the renders, and reversed the hug's line-work allowance for
the next run: a bubble never sits on ink, and a longer leader on whitespace is the first rule
to bend.

Accepted costs: ring-v1's ordering gain; new dumps differ in config (`placement`);
`numbering_check` renders each drawing three times.

## Lessons

- A guard on every candidate fixes crossings structurally, but whatever the guard rejects
  lands in a search that knows nothing of order; the ordering term moved through
  `ring_fallback`, which should be the counter for the next arm.
- The registered metric must be named exactly: the design's "over a value" meant callout
  boxes, the plan widened it, and the measurement reports both so the gate reads as
  registered.
