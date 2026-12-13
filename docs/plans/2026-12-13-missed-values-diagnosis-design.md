# Missed values on the feedback drawings: diagnosis design (2026-12-13)

Operator notes (2026-12-13, git-ignored `feedback/round2/operator-notes-2026-12-13.md`): on one
feedback drawing a value at 45°, a value left of balloon 6 and two values bottom-left of 7 are
missed; on another, at least 8 values and a whole part right of balloons 7 and 8. This is a
diagnosis, not an arm: it decides WHICH stage loses them before anything is changed.

## 1. Where a value can be lost (in pipeline order)

1. **Masked before detection**: inside the title block or a notes/marks region the locators
   found (a locator that swallows part of the drawing hides a whole part).
2. **Never detected**: the VLM detector returned no box. Sub-causes: the tile hit the token
   cap (`detect_stats.capped`), the detector does not see rotated (45°) text, or a part at the
   page edge falls between tiles.
3. **Detected, removed by stage 1** (`contained_duplicate`): not stored anywhere.
4. **Detected, moved to the tray** (stages 2-4): stored as a suggestion, shown violet in the
   review UI, never in the export.
5. **Detected and kept, but read so wrong it does not look like the value** (rare here: the
   operator reports missing balloons, not wrong ones).

## 2. Step A (CPU, operator): a fate overlay

An operator CLI `fate_overlay.py --ids <doc ids> --run <run> --out <dir outside the repo>` draws,
on each drawing's clean page at the dump's scale: confirmed rows (blue boxes), tray suggestions
(violet, labelled with their drop reason), the title box and any stored mask regions (grey),
table regions (orange), and the detect-tile grid with capped / salvaged tiles shaded. The
operator looks at the places the misses are: NO box at all → stage 1 or 2 (go to step B);
violet → the tray (which rule, a policy question); grey → a mask. Output: images for the
operator only (client pixels), plus a counts-only line per drawing for the agent (rows,
suggestions by reason, masked area fraction, capped tiles).

**Built (2026-12-13): `fate_overlay.py`** at the repo root, operator-only (it opens the drawings
and refuses an agent session). Run from your own terminal, e.g.
`python fate_overlay.py --ids <doc ids> --run r6-d1 --run r6-controltest --out ~/fate-overlay`
(`--hashes` takes salted ids instead; `--root` / `--pdfs` as in `export_share.py`). It writes
one PNG per drawing and prints one `fate <hash>: ...` counts line each, to paste to the agent.
Dumps store no detect-tile geometry, so the tile grid is never drawn: the line carries the tile
counts (`tiles_capped`, `tiles_salvaged`) instead and lists every layer a dump could not show
under `missing=`.

## 3. Step B (GPU, only if step A shows "no box"): detect-only on the 4 drawings

`predict --detect-only` (kept as a diagnostic) on the 4 feedback drawings, with the raw
detections dumped before any merge or stage-1 drop, overlaid the same way. It separates
"the detector never saw it" (then: tiling, rotation, or the detector's weights; Rung 3 showed
weights move isolated misses) from "stage 1 removed it". Requires the operator's approval of a
GPU run.

## 4. What it can lead to (registered as separate arms, after this diagnosis)

* a mask locator fix (if a mask swallowed the part);
* rotated-text detection, e.g. a second detect pass on the page rotated 45° (if step B shows
  the 45° value is never detected);
* a tray rule repricing (if the values sit in the tray).
