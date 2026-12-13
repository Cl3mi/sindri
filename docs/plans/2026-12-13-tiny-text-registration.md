# Tiny text: values far smaller than the drawing's callouts go to the tray — registration (2026-12-13)

Written before any code or pricing. Round-2 operator note (2026-12-13, git-ignored
`feedback/round2/operator-notes-2026-12-13.md`): on one feedback drawing two values are "really
really small numbers in a symbol ... like a half px font size" and must not be ballooned.

## 1. Rule `tiny_text` (drop to the tray, gold-free)

A confirmed row goes to the tray when its box height is below `k` × the median box height of
the drawing's rows that are single-line callouts. "Single-line" = box height ≤ 1.6 × its width
(not a stacked tolerance or vertical text) and `kind == "dimension"`; the median is taken over
the drawing's rows before any stage drops them, so the drop cannot move its own reference.
Height is the shorter side for vertical boxes (`policy_rules._is_vertical` convention), so
rotated text is measured across its lines. A drawing with fewer than 5 single-line dimension
rows never fires (no stable median).

Why relative: policy rules see a row, not the page's scale, and a relative test is
dpi-free. Detail views drawn at another scale print the same text height, so the drawing's
median text height is the stable reference.

Exempt: `gdt` rows (frames are tall, their cells small) and `material_core` rows (the client's
"99%" class), as in B3b.

## 2. Pricing (operator run, DERIVED)

`score --class-check --class-rules tiny_text_<k>` for `k` in {0.45, 0.55, 0.65}, as stage 5
on class_check's pinned B3 base, on train, dev and test, under B3's keep rule
(`class_check.passes_b3`): delivered and matched precision not down, `escaped_error` not up,
false detections down where it fires, `missed` ≤ +1 after re-scoring. A split with zero firings
is "not exercised".

*Clarification before pricing (2026-12-13, as built):* class_check's pinned B3 base holds
stages 1-3 only (it was pinned before B3b shipped), so the candidate runs as the stage after
stage 3 there; the table stage is not in the priced base. The median's "before any stage"
reference is the dump's stored characteristics + suggestions, which is what
`reapply_current_code` starts from; a dump predicted with stage 1 active never stored that
stage's duplicates, so they are absent from the reference as from every re-application. A plain
stage application (`apply_drop_stages`) passes no reference and takes the median over the rows
the stage is given; shipping (§4) must pass the pre-stage rows explicitly.

**Selection on train:** the largest `k` that passes on train. Dev and test are then priced at
that `k` only; dev and test results at other `k` are not eligible.

Diagnostics, outside the rule: firings per split and by kind, matched-and-correct rows dropped
(by flagged / unflagged), and whether the two feedback values are among the firings
(`feedback_class_check`, the operator's view).

## 3. Expectation, stated so it can be wrong

* Firings are rare (≤ 10 per split at k = 0.55), mostly flagged false detections inside
  symbols (surface, weld, datum) and leader-note indices.
* Risk: real small dimensions in dense detail views. The `missed` ≤ +1 clause catches them.

## 4. If it passes

Ship as drop stage 5 (after the B3b table stage), recorded in `RunConfig.extra` and the review
header like the other stages. Dumps need nothing new: the rule reads only stored boxes, so
`--reapply-policy` reproduces it on every dump.
