# Read crop without drawing lines (`crop_clean=lines`): registration (2026-12-13)

Written before any code or run. Operator (2026-12-13): "the parts itself are clean black lines;
why do the boxes sent to the OCR/VLM not include a colour logic to fixate on the black lines and
the black font values?" Today `extract._prep_crop` sends the raw RGB render around the box,
padded 24 px, with no colour or ink filtering.

## 1. Mechanism

A colour filter is a no-op on a drawing that is black ink only. What crowds the reader inside
the crop is other BLACK ink: dimension and extension lines, hatching, the part's edges. The
campaign's central finding is that the read's INPUT holds the remaining quality (box framing
−0.206 field_acc; crop pad 6 → 24 +0.049), and that extra context helps tall clipped boxes
but makes the reader more confident on rows it misreads.

Treatment: in the read crop only (never detection), remove long straight strokes: pixels on a
horizontal or vertical run longer than `L` = 2.5 × the crop's box height, or longer than 60 px,
whichever is larger (morphological opening with line kernels), painted white. Text strokes are
short and survive. Coloured pixels (chroma above 40 on 0-255) are also painted white, so a
grey or coloured centre line or stamp goes too; the digest counts how many crops had any.
Recorded as a crop knob (`SINDRI_CROP_CLEAN=lines`, absent = off) against the frozen baseline,
like `_CROP_PAD`, so a run with it differs in config.

## 2. Measurement (GPU predict run; needs the operator's approval)

One predict run on dev with the treatment against `r6-d1` (the dev control, same config
otherwise). Detection is untouched, so **gate: `n_pred` identical and per-kind matched/false
identical on kinds not relabelled by the read** (the scoping gate from Rung 3); if it fails, the
run is void.

Keep iff, on dev, then confirmed on test by a second run against `r6-controltest`'s config:
1. `escaped_error` not up (the damage counter: it moved across all three crop-pad doses);
2. delivered precision and matched precision not down;
3. `field_acc` up;
4. review cost better under ≥ 5 of 6 weightings.

## 3. Expectation, stated so it can be wrong

`field_acc` +0.01 to +0.03, concentrated on `dimension` rows ≥ 80 px tall (stacked tolerances
crossed by extension lines) and `wrong:nominal`; GD&T frames lose cell borders, so their
`char_type` could get worse (watch `read_accuracy_by_kind.gdt`). Coloured pixels appear in
< 5% of crops.
