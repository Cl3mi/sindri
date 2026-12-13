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

## 4. As built (2026-12-13, branch `feature/crop-clean-lines`; no GPU run yet)

Knob `SINDRI_CROP_CLEAN`: absent or empty = off, `lines` = on, anything else is refused with a
ValueError (`extract.resolve_crop_clean`). `app/pipeline/crop_clean.remove_lines` paints white
every pixel on a horizontal or vertical Otsu-dark run of at least `L = max(ceil(2.5 × box h),
60)` px (erode/dilate with explicit anchors, border counted as empty) and every pixel with
chroma > 40; a crop with nothing to remove comes back byte-identical. It is applied in
`extract._prep_crop` after the pad and before the upscale, so `L` is in render px of the read
box. Every `_prep_crop` caller cuts a read crop (the read loop, `app/train/dataset.py`,
`second_read`); detection never calls it, and a test pins that the detector's images are
byte-identical with the knob on. Training crops follow the knob (resolved at call time);
`second_read` uses the stored dump's setting. Recorded in `active_crop_knobs`, hence
`RunConfig.extra` and the review header, as `crop_clean: "lines"` only when on (off is the
frozen baseline). **Not built:** the digest count of crops with coloured pixels removed: the
read loop has no per-row stats hook, so §3's "< 5% of crops" stays unmeasured by this run.

**The control is `r7-control`, not `r6-d1`** (amends §2). Since r6-d1 was predicted the code
gained B3b's table stage (drop stage 4, which needs stored table regions r6-d1's dumps lack, so
`--reapply-policy` cannot reproduce it), ring-v3 placement and more, so r7-cropclean vs r6-d1
would not be a single-variable comparison. The §2 gate and keep rule therefore compare
`r7-cropclean` against `r7-control`, a matched control predicted on the same code with exactly
the arm's env minus `SINDRI_CROP_CLEAN` (= r6d1's env); a test pins that the two podman command
lines differ only in that knob and the run name. r7-control also measures B3b's table stage
natively.

GPU stages (operator, on the GPU host; not run): `r7control` → `r7-control` and `cropclean` →
`r7-cropclean`, both dev, on the SAME GPU index, one after the other in one queue:

    tmux new -d -s cropclean '~/sindri/run_gpu_queue.sh <free gpu index> r7control cropclean'

Score both under the scope policy and compare `r7-cropclean` against `r7-control`.

**Preview stages, NOT the measurement** (operator, 2026-12-13; branch
`feature/predict-docs-file`). `fb4control` → `fb4-control` and `fb4cropclean` → `fb4-cropclean`
carry exactly r7control's and cropclean's env but predict only the 4 client feedback drawings,
listed by hand on the host in `<data root>/meta/feedback4.txt` (one id per line; never in the
repo) and passed as `runner predict --docs-file`; a stage stops before podman if that file is
missing. They exist so the operator can look at renders before paying for the dev runs. They
select no split, are never scored as one, and decide nothing in §2: the gate and keep rule stay
`r7-cropclean` vs `r7-control` on dev.
