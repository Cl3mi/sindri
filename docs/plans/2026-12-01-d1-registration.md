# D1 registration: salvage truncated detection lists, cap 2048

Registered 2026-12-01, BEFORE any r6 run. Plan: `2026-12-01-f2b-d1-plan.md` (Tasks 2-4);
background: `2026-12-01-feedback-round2-plan.md` §2.

## Hypothesis

`VLMBackend.detect_regions` generated at most 1024 new tokens. A dense tile's JSON
array is cut off mid-item, `json.loads` of the `find("[")..rfind("]")` slice fails,
and the whole tile came back `[]`. The operator saw whole parts with no balloons.
D1 changes two things: a cut-off list keeps its complete leading items
(`parse_detections_status`), and the cap is now 2048 (`SINDRI_DETECT_MAX_TOKENS`,
recorded in `RunConfig.extra` as `detect_max_tokens` when it differs from the
frozen 1024; a malformed value is refused, not defaulted). Both VLM backends use it.

## What r6 is (and is not)

`r6-control` / `r6-controltest` are the **shipping configuration**: D1 **plus** the
pre-read plain-rectangle drop (`fa1cb6f`, 2026-10-20, `SINDRI_DROP_PLAIN_RECTS`,
default on, recorded as `detect_filters`) **plus** every post-read change since r5.
They answer "what does the product now do", not "what does D1 do".

r5 predates the plain-rectangle filter, and `score --reapply-policy` is post-read
only, so a reapplied r5 does NOT contain it. An earlier draft of this note claimed
the cap and salvage were the only pre-read changes since r5; that was wrong.

### Every pre-read change since r5 (`git log --since=2026-10-06` over `detect.py`,
`extract.py`, `render.py`, `boxes.py`, `title_block.py`, `ocr/`)

| Commit | Date | Pre-read? | Effect |
|---|---|---|---|
| `fa1cb6f` plain-rectangle drop (`boxes.find_plain_rectangles`, `extract.drop_plain_rectangle_detections`) | 2026-10-20 | **yes** | drops boxed callouts that are plain single-cell rectangles before the reads; default on. The only pre-read change besides D1 |
| `4b6ad18` verifier arm (`vlm_backend.py`) | 2026-10-06 | no | adds verifier methods; the verify command is a separate path |
| `65f4c4c`, `75cd821`, `a1e28f2`, `3c80699` (`extract.py`) | 2026-10-06 to 11-29 | no | suggestion tray, tray reasons, placement radius, numbering: all after the reads |
| D1 (this branch) | 2026-12-01 | yes | salvage + cap 2048 |

Post-read and therefore reproduced by `--reapply-policy`: value conventions A, B1
stage 3, `limit_filled`, drop stages, numbering. Nothing in `render.py` or
`title_block.py` changed.

## Runs

* `r6-control` (dev), `r6-controltest` (test): shipping configuration, no knob set.
* `r6-d1` (dev only): the same code with `SINDRI_DROP_PLAIN_RECTS=0`, i.e. **D1
  alone**. Stage `r6d1`. There is deliberately no test-split attribution arm.
* Run as `run_gpu_queue.sh <gpu> r6control r6controltest r6d1`; scored scoped
  (`--max-pages 1 --dpi 300 --exclude-clamped`).

## Attribution (pre-registered)

Baselines are r5 dumps **reapplied under today's code** (`score --reapply-policy`
on `r5-control` / `r5-controltest`; e.g. `b1-reapply4-*`, regenerated if the policy
has moved since). Then, on dev:

1. **D1's own effect** = `r6-d1` vs reapplied r5. The only differences are the
   salvage and the cap (post-read policy identical on both sides; greedy decoding).
2. **The filter's effect** = `r6-control` vs `r6-d1`.
3. **Shipping gate** = `r6-control` vs reapplied r5, on dev AND test.

## Prediction and decision

* **Shipping gate (3):** `missed` falls on dev and on test, `escaped_error` rises by at
  most 2 on either split, and `auto_accept.delivered_precision` falls by at most 0.02
  on either split. Reapplied baselines for orientation: dev missed 106, test 127.
* **D1 claim (1), dev only:** `missed` falls (`r6-d1` vs reapplied r5). A fall in (3)
  with none in (1) means the filter or something else, not D1: say so.
* **The filter (2)** is reported, not gated: it removes false balloons by design and
  may cost matched ones. Read `missed` and `false_detection` both.
* **Telemetry gate, in terms of `capped` and `salvaged`.** `detect_stats` per run
  (counts only; `tiles = ok + salvaged + failed + empty + unknown + error`, `capped`
  overlays it):
  * the mechanism is CONFIRMED if `capped > 0` on `r6-d1` AND `salvaged > 0` on
    `r6-control`/`r6-d1`, and the dumps' `capped` falls versus what a 1024 cap would
    give is not measurable here, so read `capped` as "tiles that still hit 2048";
  * `capped` ≈ 0 and `salvaged` ≈ 0 means truncation was not happening at this tile
    size, and any recall change has another cause (the filter, numbering-independent
    detection changes): do not credit D1;
  * `capped > 0` with `salvaged == 0` means the list ended cleanly at the cap, which is
    rare; investigate before reading anything into it;
  * `capped` still large at 2048 means the cap is still binding: a higher dose is a
    separate registered arm, not a tweak here;
  * `error > 0` means backend exceptions lost tiles; `failed`/`empty` > 0 are parse
    outcomes (not exceptions); `detect_not_measured` must be 0 on every r6 run and
    `unknown` must be 0 on the VLM backend.

## Checklist

The operator's per-drawing "missing balloons" counts (`feedback/ROUND2.md`) checked
against the r6 renders: drawings reported with zero balloons should now have some.
Only counts come back to the agent.
