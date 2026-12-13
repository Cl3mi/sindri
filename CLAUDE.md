# Sindri — working notes for agents

Auto-balloons engineering drawings: detect inspection characteristics with a VLM,
read their values, and score the result against client gold in expected **reviewer
effort** rather than raw accuracy. `app/pipeline/` is the product; `app/eval/` is
the measurement harness. They are deliberately separate — eval never imports
pipeline internals that move under tuning.

**Structure and rationale live elsewhere:** `ARCHITECTURE.md` is the entry point for how
the system is built and why, `docs/adr/` holds the decision records (12, written
retroactively 2026-11-21 from `docs/plans/`), `EXPERIMENTS.md` is the append-only log of
every run (config, result, decision), and `README.md` is the run guide. This file
stays the working log (measurements, dead ends, traps). When a figure here and an ADR
disagree, the committed digest in `docs/eval/` wins; ADR figures were re-checked against
those digests on 2026-11-21.

## 1. Hard rules — the client corpus is under NDA

A guard hook (`~/.claude/hooks/sindri-guard.py`) enforces this. It is not
advisory, and it has been right every single time it fired.

* Protected root: `/home/clemi/sindri-client-data`. Full rationale in
  `docs/eval/DATA-HANDLING.md`.
* Only the reviewed CLI may touch it: `python3 -m app.eval.runner
  <probe|headers|ingest|split|predict|score|compare|summary|variants>`, plus
  `setup_client_data.py` and `sync_client_data.sh`.
* **`runner review-serve` and `review-tally` are the OPERATOR's, and are
  deliberately NOT in that allowlist.** They read a review deck `score
  --review-deck` writes inside the protected root, full of client text; only
  the counts-only tally in `docs/eval/` is for an agent. Do not add them to
  the guard. **The guard does not cover a plain `curl` to the running review
  app** — its session token is the protection, so never ask for, or accept,
  the link `review-serve` prints. **`runner campaign-deck` is the same kind of
  tool** (C2's drill-down into a campaign grading report, with crops of the
  original drawings): operator-only, not in the allowlist, never run by an
  agent, its link never accepted.
* **Single, unpiped, unchained commands only.** These are all denied and each one
  has actually cost time here: `cmd | tail`, `cmd && cmd`, `cmd > file`, a heredoc
  whose body mentions the root, and `ls` on the root itself. Run the sanctioned
  command bare, then post-process in a *separate* call that names no protected
  path.
* A bare `.pdf` anywhere in a command string is denied. Put throwaway scripts in
  the scratchpad and run them by path.
* Never read `*.pdf`, spreadsheets, `*.gold.json`, `*.pred.json`,
  `*.report.json`, `doc_id_map*`. Use `runner summary` — it is the only
  sanctioned view of a run: aggregate metrics, salted ids, no client values.
* Corpus layout (you cannot `ls` it; this is from `setup_client_data.py`):
  `corpus/{originals,stamped,excel}` + `gold/ runs/ reports/ meta/`.
  `originals` = clean drawings the pipeline reads. `stamped` = ballooned
  drawings gold positions come from. **They are different files.**
* **The runner refuses unsafe `--out` paths itself** (digests outside the root with
  their own `kind` marker; client-value files only in the root's `reports/`,
  `meta/`, `runs/<name>`, `gold`; see §2, "RUNNER OUTPUT FLAGS ARE HARDENED"). A
  refusal is a fixed sentence and exit 1 — fix the path, never the checker.
* **Never widen the guard.** Re-verify after any change:
  `bash ~/.claude/hooks/test-sindri-guard.sh` → `51 passed, 0 failed`.

### Showing the client some drawings

Request shape: "export a few good and a few problematic drawing/Excel pairs".
Full procedure also in the `share-pack` skill (`.claude/skills/share-pack/SKILL.md`),
but a session not started from this tree will not load it, so it is here too.

**You select; the operator exports.** The export opens client PDFs, which the
guard blocks for agents, so never try to run `export_share.py` or copy files.
You hand the operator ONE command. Each step is its own unchained Bash call:

1. Digests (counts + salted ids only; dev and test, never train; never
   `--show-ids`). Shipped-policy controls: `r4-control-scoped` (dev),
   `r4-controltest-scoped` (test); newer runs are in `docs/eval/*-summary.json`:
   `python -m app.eval.runner summary ~/sindri-client-data/reports/<run>.report.json --per-doc --out <scratchpad>/dev.json`
2. Select, mapping each digest to its predict RUN DIR (report name minus
   `-scoped`), writing the manifest outside the repo so it survives the session:
   `python -m app.eval.share_select --digest r4-control=<scratchpad>/dev.json --digest r4-controltest=<scratchpad>/test.json --great 3 --problem 2 --out ~/client-share-manifest.json`
3. Give the operator, for their own terminal:
   `cd <this worktree> && python export_share.py --manifest ~/client-share-manifest.json --out ~/client-share`
   It writes `<part>.xlsx` + `<part>_ballooned.pdf` per pick and prints hashes
   only, so the operator can paste the output back for a check.

Selection defaults (`app/eval/share_select.py`; every one is a flag): at least
15 gold rows; **great** = recall >= 0.55 with escaped_error <= 10% of gold, best
recall first; **problem** = same escaped ceiling, recall in [0.3, 0.55), one
over-detection flavour then one misses flavour. The escaped ceiling is the
client's precision-over-recall rule: never show a wrong value delivered
unflagged. If it warns it is short, loosen a flag, not that ceiling. For criteria
the flags cannot say, read `per_doc` from the digest and write the same manifest
shape (`{"runs": [{"run": "<run dir>", "hashes": [...]}]}`).

Things that cost time or trust: the export is OUR prediction (confirmed rows
only, tray suggestions excluded) rendered onto the clean drawing -- never the
client's stamped drawings or Excel gold, which must not be passed off as ours.
Run dir names (`r4-control`, ...) are inferred from `run_gpu_queue.sh`; a wrong
one prints `SKIP <hash>: no dump` and exits nonzero. Hashes resolve against
`~/.claude/sindri-doc-salt`, so the operator's machine must hold the same salt.
Tell the operator to eyeball the "problem" pairs before sending: counts cannot
show whether extra balloons are dimensions the client chose not to balloon.
The export folder and the manifest stay out of git and out of the repo.

## 2. Where things stand

**NEWEST (2026-12-13): round 3 is BUILT, every arm awaits the operator's measurement.**
All on main, registered before code (`docs/plans/2026-12-13-*`):
* B3b table drop SHIPPED (stage 4, regions stored; share packs apply it on their own render).
* `ring-v3` is PLACEMENT (F3.2: bubbles never on ink, cluster rule, 240 pt stretch;
  `feedback/f17/measure.sh`, judge with `feedback/f17/diag.py` by design §4; unmeasured, revert
  = `ring.PLACEMENT`).
* `tiny_text_{045,055,065}` candidates, NOT active (`feedback/round3/tiny_text.sh`; select the
  largest passing k on train).
* `fate_overlay.py` (missed-value diagnosis step A, `feedback/round3/fate.sh`).
* `SINDRI_CROP_CLEAN=lines` read-crop knob, off (GPU stages `r7control cropclean`, judged
  r7-cropclean vs r7-control; needs operator approval; r7-control also measures B3b natively).

Operator notes behind all of it: git-ignored `feedback/round2/operator-notes-2026-12-13.md`.
Suite 4173 passed.

**(2026-12-07): READ `docs/plans/2026-12-07-round2-close-handoff.md` FIRST.**
Round 2's numbering and placement work is done:
* F1.3a was not kept;
* F1.3b (`views-spiral-v4`) and F3 (`ring-v1`) shipped by operator override (ADR 0013, 0014);
* `feedback_class_check` is fixed.

What is open (share pack, client questions, push, owed runs) is in that handoff and in
`ROADMAP.md`. The earlier `2026-12-07-session-handoff.md` explains the round-2 path and
its long-term goal.

**(2026-11-26) the client's first feedback round is in, and a reader
for it is merged** (`app/feedback/`, operator CLI `read_feedback.py`). Open
items, in order: `docs/plans/2026-11-26-session-handoff.md`. The workbooks in
the git-ignored `feedback/` may be read by an agent (operator decision,
`docs/eval/DATA-HANDLING.md` "Client feedback"); the marked-up PDFs may not.

**VALUE CONVENTIONS SHIPPED (2026-11-27, feedback sub-project A,
`docs/plans/2026-11-27-value-conventions-result.md`, DERIVED).**
`app/pipeline/conventions.py` holds the client's column rules as named rules
that `parse_value` runs last: `angle_type`, `edge_break`, `single_tolerance`
(a lone tolerance goes in the column its sign names, the other is 0 — the O-TOL
bug the client saw), `min_limit`, `max_limit`, `surface_profile` (GD&T path).
`BASELINE` (`("radius_max",)`) is FROZEN and reproduces the old parse exactly;
`ACTIVE` is recorded in `RunConfig.extra["conventions"]`, the review header and
the `--reapply-policy` record. **Every dump predicted from now on therefore
differs in config from the r5 controls**; `compare_runs` warns "value
conventions differ". Re-parse old dumps with their own conventions
(`reparse._dump_conventions`), never ACTIVE. Training targets stay on BASELINE
(`targets._verified`). Gold's Winkel/Angle labels are WEAK synonyms (they never
make a resolved label ambiguous). The export names the general-tolerance
standard in Title Block row 2, never a computed value. Price: 0 breaks on any
split; dev −0.20, test +1.91 (n.s.), and test precision 0.958 → 0.929 from ONE
MIN-row misread that `no_tolerance` had been catching by accident. **The
follow-up flag `limit_filled` is ACTIVE** (it keeps MIN/MAX-filled rows in
review). It undoes that damage: escaped 11→6 / 7→6 / 2→1, and test is back to
precision 0.958. It was **kept by operator override**: it failed its registered
"6 of 6 weightings" clause, which penalises any flag that returns correct rows to
review, so do not register that clause for a flag arm again
(`2026-11-27-limit-flag-registration.md`, Result). **The Bash tool's processes cannot
see the client-data root** (and have a private /tmp), so runner commands on
real data are the operator's: give them ONE script in a git-ignored folder
inside the worktree and read the counts-only outputs it leaves there.

**BALLOONING POLICY B1 STAGE 3 SHIPPED (2026-11-28, feedback sub-project B1,
`docs/plans/2026-11-28-ballooning-policy-result.md`, DERIVED).**
`ACTIVE_DROP_STAGES` has a third stage, `count_multiplier`,
`theoretical_no_nominal`, `note_number_list`, and `ACTIVE_FLAG_RULES` gains
`material_core` (keeps material rows in review). Priced exactly from stored
dumps, not yet predicted: it removes flagged false balloons (train 20, dev 10,
test 5) at the price of 12 / 5 / 1 matched balloons moved to the tray.
**Confirmed by `--reapply-policy` (result doc §4):** the shipped code
reproduces the sum of the per-rule arms on every taxonomy key, and against the
last shipped state (r5, `limitflag-reapply-*`) false detections fall dev
267 → 254 / test 115 → 110 with delivered precision, matched precision and
`escaped_error` unchanged; missed +2 / +1, cost −0.53 / −0.09 (n.s.).
Rejected:
`gdt_no_zone`, `single_letter`, `dimension_no_value`, `reference_dim` (never
fires; no `SINDRI_BALLOON_REFERENCE`). **Every dump predicted from now on
differs in `drop_rules` and `flag_rules` from the r5 controls.**
`app/eval/class_check.py` and `drop_check.py` keep their PINNED bases, on
purpose. **The tray can now hold FLAGGED rows** (stage 3 fires on flagged
rows): a suggestion with `needs_review` is still not a balloon, so it counts in
no flag total, blocks no Finish, and is graded `suggestion_*`; its tooltip is
"Not ballooned" plus its own reasons, and the filter is labelled
"Suggestions", not "Low confidence".

**REGION REMOVAL B2 SHIPPED (2026-11-28, feedback sub-project B2,
`docs/plans/2026-11-28-b2-region-removal-design.md`).** The reviewer UI's
X tool removes every balloon AND suggestion whose anchor-box centre (bubble if
no anchor) lies in a drawn region — for a second, uninspected article or the
material table. The preview journals nothing until a reason is picked from
`REGION_REASONS` (`other_article`, `excluded_table`; disjoint from
`DELETE_REASONS`, mirrored in `reasons.js`); one journal event
`delete_region {box, ids, reason}` carries the ids decided at preview time and
replay never recomputes them from the box. Grading keeps `phantom` /
`suggestion_deleted` with `region: True`; the C2 digest counts them apart
(`regions`, `region_phantom`, ...) and quotes `precision_excl_region` /
`unflagged_precision_excl_region` BESIDE the unchanged precision figures. No
pipeline output changed; not priced. Suggesting the region automatically
(`boxes.find_plain_rectangles`) is a separate, priceable arm.

**F1 NUMBERING KEPT (2026-11-29, feedback sub-project F1; result in the
registration's §7: long jumps dev 202 → 93, test 116 → 64, every feedback
drawing down, ink views on 39 of 39, renumbered and pos-reversed re-scores
identical; operator: much better, not yet good enough → F1.2 = fold small
islands into parts, hull-peeled layers, table-grid lines as barriers, a
next-balloon-rank metric).** Design: `docs/plans/2026-11-29-f1-numbering-design.md`.
Balloons are numbered per
view (views in reading order) and, inside a view, clockwise from the top-left
corner, outside-in (`app/pipeline/numbering.py`, rule `views-spiral-v1`). Views
come from ink islands (`app/pipeline/views.py`), callout clusters as the
fallback; `ExtractionResult.views/views_method/title_box` carry them to the
review UI, whose `renumber()` (`numbering.js`) applies the same rule. A seeded
fuzzer (`tests/test_numbering_parity.py`) pins the JS and Python orders; if it
fails, the two have drifted. Records from before F1 have no views and keep the
banded order. `pos` is a key and a matching tie-break; the identity re-score plus a
pos-reversed control separate the two. The cluster fallback fragments
(0.58 to 0.74 clusters per balloon on the feedback marks) and is untuned, but
it never ran on real drawings. Measured with the operator CLI
`numbering_check.py` plus `feedback/f1/measure.sh` (git-ignored); the
agent-side feedback-marks numbers in the registration were seen first and are
diagnostic only. **F1.2 KEPT (2026-12-01; rule `views-spiral-v2`: hull layers, satellite folding, grid-line barriers, next-balloon rank metric).** hard_steps v1 → v2 dev 160 → 152, test 121 → 103 (banded 273 / 177); identity and reversal 0.0; operator: "the logic worked great" (`docs/plans/2026-11-29-f1.2-numbering-registration.md` §7). What remains is in `docs/plans/2026-12-01-feedback-round2-plan.md`: F2b coordinate frame, D1 detect truncation, B3 table/duplicate drops, F1.3, F3 placement.
**F1.3a NOT KEPT (2026-12-07, `docs/plans/2026-12-07-f1.3a-parts-result.md`; v2 ships again).**
Rule `views-spiral-v3` (parts by INK ≥ 10% of the largest island, balloons by the island under
the anchor, stored as `Characteristic.view`) failed term 1: hard_steps dev 153 → 154, test
103 → 108, feedback 1 of 4 lower. Fault (b), the L-box, is rare (6 rows per split); the damage is
ink DEMOTING small detail views that hold balloons. The code stays as dormant tooling:
`detect_views_v3`, `order_indices(membership=)` (v2 when unused; the parity fuzzer covers it),
`refresh_result(rule=...)` (default now v4, below), `export_share.py --numbering`. A moved anchor forgets its `view`. Identity AND pos-reversal re-score at Δ 0.0, so
`pos` never reaches scoring on dev/test and F1's identity term cannot fail there.
**F1.3b SHIPPED BY OPERATOR OVERRIDE (2026-12-07, `docs/plans/2026-12-07-f1.3b-outline-spiral-result.md`).**
Rule `views-spiral-v4`: each ink view's island outline (dilated envelope, ≤ 64 vertices) is stored
as `ExtractionResult.view_outlines` (aligned with `views`; None = v2 hull layers, every pre-v4
record). Balloons are peeled into depth bands from it, each band read clockwise along the outline,
each later band starting where the previous ended, so a part ends inside. `closes_on_start` fell
dev 5 → 0, feedback 3 → 0, but registered terms failed on test: hard_steps 103 → 109 (dev 153 → 141),
test closes 0 → 1. `refresh_result` defaults to `rule="v4"`. The review UI numbers CONFIRMED rows only
(suggestions follow, pos 0), matching extract/export. Python↔JS parity covers outlines (the fuzzer
sends rect/L/U and malformed ones). Watch `69872454` (worse on test and feedback).
**F3 RING PLACEMENT SHIPPED BY OPERATOR OVERRIDE (2026-12-07, `docs/plans/2026-12-07-f3-ring-placement-result.md`).**
`ring-v1` (`app/pipeline/ring.py`, the ring pass in `place.place_balloons`): outer-band bubbles sit just
outside each part's stored outline, spread in number order (isotonic spacing, 2r + clearance), nudged
outward if blocked, else nearest and counted; inner/title/unoutlined/tray balloons keep nearest. Bubble
hard_steps fell (dev 159 → 152, test 122 → 111) but registered term 1 FAILED: leader crossings dev
5 → 13, test 29 → 47, feedback 1 → 8; fallbacks 19% / 33%; leaders over ink +45%. The ring sits outside
the DILATED envelope, which already holds the part's dimensions. `refresh_result` defaults to
`placement="ring"`, `export_share.py --placement nearest` restores the old one, and `PLACEMENT` is recorded
in RunConfig.extra, the review header and campaign.json (so new dumps differ in config from older ones).
`numbering_check` places twice and reports crossings, bubbles/leaders on ink, leader mm and bubble rank.
**B3b SHIPPED AS DROP STAGE 4 (2026-12-13, as registered; `docs/plans/2026-12-07-b3b-table-drop-result.md` §3).**
The client says no table is ballooned. After stages 1-3 and the flags, every confirmed row whose box
centre is in a ruled table (`tables.table_regions`, found once on the UNMASKED page) moves to the tray
with `tables.TABLE_REASON`; GD&T and `material_core` rows are spared. The regions are stored as
`ExtractionResult.table_regions` (None = not measured, every older dump). `--reapply-policy` applies
stage 4 only where they are stored and reports `reapplied_policy.table_drop_not_measured` (scored
docs without them; every dump before this ship); callers naming their own stages
(`class_check`, `drop_check`) keep their pinned bases. Recorded as `table_drop: "b3b-v1"` in
RunConfig.extra, the review header and campaign.json (switch: `tables.ACTIVE_TABLE_DROP`), **so every
dump predicted from now on differs in config from r6**. `export_share.refresh_result(drop_tables=True)`
applies it on its own render, so share packs and campaign bundles stop ballooning tables with no
GPU run; `numbering_check` and `feedback_class_check` pin it off. Not measured natively yet.
**F3.1 RING-V2 SHIPPED BY OPERATOR OVERRIDE (2026-12-13, `docs/plans/2026-12-13-f3.1-clean-leaders-result.md`, ADR 0015).**
`placement="ring"` now means `ring-v2`: every spot passes `leaders.LeaderGuard` (the export's own leader,
pinned to `ballooned_pdf._leader_segment`, meets no other callout or bubble, crosses no placed leader, is
≤ 120 pt from its callout); last resort `_hug`, counted `forced`; tray placed after with `prior=` the
confirmed rows; a guard exception re-places by ring-v1 (`v2_failed`). `--placement ring-v1 | nearest`
reproduce the old rules exactly. Crossings (nearest/v1/v2) dev 5/13/1, test 29/47/2, feedback 1/8/0;
leaders over callouts 0 and far leaders 0 everywhere; but registered term 3 FAILED (bubble hard_steps
160 vs nearest 159, 124 vs 122: rejected ring spots fall to the order-blind nearest search). Forced 2.3% /
9.2% (test: 29 of 42 overlapped callouts); hugs allowed line work, so bubbles on ink rose (test 4 → 32).
**Operator, for the next placement run: a bubble NEVER sits on ink; when no spot passes, a longer leader on
whitespace bends first** (crossings and over-value stay forbidden). `numbering_check` now places three
times; term 1 is `leaders_over_callouts` (registered: callout boxes), `leaders_over_values` adds bubbles.

**D1 SHIPPED, PLAIN-RECT FILTER OFF (2026-12-02, r6 MEASURED, `docs/plans/2026-12-01-d1-result.md`).**
The registered shipping gate FAILED on dev (missed 106 → 115) and the attribution says why:
D1 alone (`r6-d1`) passes (missed 106 → 104, escaped 6 → 6, 13 of 15 dev docs bit-identical),
and the plain-rectangle filter (`fa1cb6f`, default-on since 2026-10-20, never measured before)
drops 15 boxed callouts gold DOES balloon (missed +11, escaped +2, matched precision 0.875 →
0.840). Operator: ship D1, filter **OFF by default** (`SINDRI_DROP_PLAIN_RECTS=1` turns it on;
recorded as `detect_filters` only when on). **Dev control is now `r6-d1`** (= the shipped
config); **test has no measured run of it** (`r6-controltest` has the filter on), so test
compares against `r6base-reapply-test` (DERIVED) until a predict run is made. Salvage is real
but rare (4 of 1056 / 2 of 452 tiles); the cap still binds on 2 tiles per split. Also from r6:
the detector can return boxes wholly OFF the page, which crashed 3 documents in `_prep_crop`;
`extract._drop_off_page` drops them (0 degenerate rows in all 59 dumps, so the crashed docs
were resumed, not re-run). **The GPU host's CDI is broken since 2026-11-10; the queue uses
`~/bin/podman-gpu`** (`0cf5082`). `predict` exits 0 when single documents fail, so a
`.complete` marker does not mean every document has a dump: grep the log for `FAILED`.
Below, the as-built note.
**F2b + D1 BUILT (2026-12-01, `docs/plans/2026-12-01-f2b-d1-plan.md`; D1 registration `2026-12-01-d1-registration.md`).**
F2b: `ballooned_pdf.py` drew balloons at render-pixel/scale as if that were PyMuPDF's
draw frame, but `render_page` rasterises the page as DISPLAYED, so on a `/Rotate` page
every balloon was rotated about the page. Now it works in the visible frame and derotates
at the drawing call, text with `rotate=`; PyMuPDF 1.24's draw frame loses the crop origin on a
rotated page (its `transformation_matrix` rotated branch), so the point is pre-shifted by
`(cb.x0, cb.y1 - mb.y1)` (`tests/test_ballooned_pdf_frame.py`: four rotations x plain, crop,
offset and negative MediaBox, and a pin that fails if PyMuPDF fixes the quirk). `remove_rotation()`
was tried and REJECTED: it changes what renders on any cropped page. Rotation 0 takes no
transform, so unrotated output is byte-identical to before. An offset crop box ALONE was never
broken. Audit, report-only: `dump.to_points` (scoring) and
`campaign_deck` use `page_rect + px/scale`, the visible frame, so they agree with the render
but not with a gold frame taken from a rotated stamped page (unverified; a separate
decision, scoring untouched); mm conversions are scale-only and rotation-invariant;
`export_render` / `export_share` go through `render_ballooned_pdf` and inherit the fix.
D1: the detect call's 1024-token cap cut a dense tile's JSON list mid-item and the old parser
returned `[]` for the WHOLE tile. `parse_detections_status` keeps the complete leading items
(`ok`/`salvaged`/`empty`/`failed`), `ExtractionResult.detect_stats` and the digest's
`detect_stats` / `detect_not_measured` count tiles (`error` = backend raised, `unknown` =
backend reports nothing, `capped` = hit the token budget; None / not-measured on every older
dump), and `SINDRI_DETECT_MAX_TOKENS` defaults to 2048 (a malformed value is REFUSED), recorded
as `detect_max_tokens` against a FROZEN 1024 baseline. r6 (`r6control`, `r6controltest`) is the
SHIPPING config: D1 plus the pre-read plain-rectangle drop (`fa1cb6f`, which r5 predates and
`--reapply-policy` cannot reproduce); `r6d1` (dev only, `SINDRI_DROP_PLAIN_RECTS=0`) isolates D1.
Attribute against r5 REAPPLIED under today's code; gate in terms of `capped`/`salvaged`.

**Read `docs/plans/2026-11-05-h4-h9-hardening-note.md` (newest: H4-H9 and H8 merged) and
`docs/plans/2026-10-30-session-handoff.md` first (H2/H3 merged, phase 2
plan refreshed, new-device checklist, gold must be re-ingested), then
`docs/plans/2026-10-29-session-handoff.md` (review UX batch 3 merged, operator inspects the pilot), then
`docs/plans/2026-10-28-session-handoff.md`, then `docs/plans/2026-10-23-session-handoff.md`, the
state of play before it: the client review campaign (C1 review app + VPS deploy, C2
grading + findings digest) is built and merged, and it lists the hardening
backlog (H1: old `runner` `--out` flags can write anywhere), the pilot
checklist and the roadmap.** Then read
`docs/plans/2026-10-07-session-handoff.md`, which is the state of play for the
precision direction: the automated-precision direction is CLOSED and fully written up
(current quality, MEASURED: delivered precision dev 0.526 / test 0.958; what
shipped, what closed, what is parked), and the next direction is
human-in-the-loop (grading recommendations against reviewer actions, cognitive
forcing).** It supersedes `2026-09-26-session-handoff.md`. For device setup on
a fresh clone, `docs/plans/2026-09-17-session-handoff.md` §1 still applies.
Everything below is the durable summary.

**THE PIPELINE NOW FLAGS AND DROPS BY POLICY, BY DEFAULT** (2026-09-25/26,
`docs/plans/2026-09-25-policy-arms-result.md`). `app/pipeline/policy_rules.py`
holds gold-free post-read rules; three are ACTIVE — flags `nondim_kind`
(gdt/surface/note/boxed rows, which read at 0.00-0.18) and `no_tolerance` (a
dimension with no tolerance read; gold carries the general tolerance on nearly
every row, so it is wrong by construction), and the drop `contained_duplicate`.
They are recorded in `RunConfig.extra` (`flag_rules`/`drop_rules`), so every
dump predicted from now on differs in config from every `r3-*` dump.
**MEASURED on dev (2026-09-27, `r4-control`): 131.87 → 118.73, −13.13, ci95
[−18.0, −8.7], better on 15 of 15 documents and under 6 of 6 weightings**;
`escaped_error` 64 → 17, auto-accept precision **0.53 → 0.80**, recall
unchanged, field_acc 0.5291 → 0.5381. `experiment.py`: WIN, best arm on record.
It reproduced the DERIVED prediction (`score --reapply-policy`) on every digest
aggregate to the decimal — the offline pricing is exact, not an estimate.
**Test is now MEASURED too: `r4-controltest` = 149.82** (2026-10-06,
`docs/plans/2026-10-06-r4controltest-result.md`; derived was 149.73). Missed
reproduced exactly (108), but auto-accept precision is **0.684** (24 silent
errors of 76 auto-accepted) and pad 24's dev gain did not carry over to test
(+0.09, 3/6, precision −0.014). **`r4-control` (118.73) is the dev control and
`r4-controltest` (149.82) the test control for every later arm — never compare
a new arm against an `r3-*` control** (`compare_runs` warns when the review
policy differs; against a `--reapply-policy` report that warning is spurious).

**THE CLIENT RANKS PRECISION OVER RECALL** (operator, 2026-10-05): every
delivered value must be true, and that matters more than finding every value.
`weights.json` (miss 10 > escaped 5 > false 2) encodes the opposite, so judge
arms on auto-accept precision and silent errors first, then false detections,
then recall, until the client's own weights arrive.

**AND THE MATCHED-ONLY PRECISION HID MOST OF THE PROBLEM.**
`auto_accept.delivered_precision` (2026-10-06) also counts false detections
that ship UNFLAGGED, which are phantom values nobody is asked to check: **dev
0.419** (70 correct, 17 wrong, **80 phantoms**), **test 0.536** (52 / 24 / 21),
against matched-only 0.805 / 0.684. Under today's weights flagging a phantom
changes nothing (false = 2 either way), so review cost is blind to the client's
first priority. Quote delivered precision alongside the matched one.
Caveat: "phantom" means "not in gold", and gold balloons a strict subset of
what the client inspects, so some may be real dimensions the client chose not
to balloon. They are still balloons the client would have to delete.

**PHANTOM DROPS SHIPPED (2026-10-06, `docs/plans/2026-10-06-phantom-drops-result.md`)**
as drop STAGE 2: `conf_below_099 + material_kind + tight_cluster`, each firing
only on a row that would ship unflagged. Registered, selected on train, passed
dev and test (DERIVED, exact): **delivered precision train 0.577 → 0.888, dev
0.419 → 0.526, test 0.536 → 0.958**, matched precision up on all three. The
price: auto-accept rate dev 0.225 → 0.132, test 0.178 → 0.079, 29 correct values
per split dropped. Dev missed its band: **30 dev phantoms read at ≥ 0.99**, out
of reach of any confidence rule, and they are the verifier's target.
**Drops are STAGES** (`ACTIVE_DROP_STAGES`), each judged on what the previous
stage left, because that is how each was priced; `active_drop_rules()` is for
recording only. **Flags must precede drops** now, since stage 2 reads
`needs_review`. **MEASURED natively: `r5-control` (dev 117.87) and
`r5-controltest` (test 148.82) reproduce the derived digests identically on all
37 aggregates each. They are now the dev and test controls for every later
arm** (r4-* are one stage behind).

**DROPPED VALUES ARE NOT LOST ANY MORE: the suggestion tray** (2026-10-07,
`docs/plans/2026-10-07-suggestion-tray-design.md`). Rows removed by drop stage
2 and later go to `ExtractionResult.suggestions`, NOT `characteristics`. The
reviewer UI shows them in the existing table and on the drawing in violet
(`◌ –`, dashed `?` balloon), edited inline as usual. They are confirmed with
Accept or `Y` only inside the "Suggestions" filter (or when ticked), and
**never exported unconfirmed** (UI and server both filter). Stage-1 duplicates
still vanish. The scorer reads `characteristics` only, and
`reapply_current_code` starts from `characteristics + suggestions`;
re-scoring `r5-control` / `r5-controltest` through the tray code is identical
on all 40 digest keys. UI rules have node tests (`tests/js/`, run inside
pytest; they skip without node).

**REVIEW CAPTURE (HITL phase 1,
`docs/plans/2026-10-07-hitl-review-grading-design.md`).** Every extraction
writes `header.json` and `proposal.json` server-side into the review dir
(`SINDRI_REVIEW_DIR`, default `<SINDRI_DATA_DIR>/reviews`), the UI appends net
reviewer operations to `events.jsonl`, and Finish & Export — a single button —
is single-flight and gated on unresolved flagged rows; it seals
`sealed/rN.json` by replaying the journal on the server-held proposal, and the
exports are rendered server-side from that sealed revision (batch B1 below).
Since B1 the journal is mandatory: a failed review-record write fails the
drawing (with Retry) rather than shipping an unrecorded review. The progress
bar reads "resolved · unchecked" instead of counting unflagged rows as
reviewed, so an untouched low-confidence row no longer looks done. **That
directory is client data under §1.** `tests/conftest.py` gives every test its
own data and review dir, so an ambient `SINDRI_DATA_DIR` /
`SINDRI_REVIEW_DIR` in a developer's shell can never make the suite write
real records; and
`tests/review/test_journal_replay_parity.py` fuzzes the JS↔Python replay
contract directly — if it fails, `state.js`'s ops and `app/review/replay.py`
have drifted apart. Phases 2-5 (forcing, grading, dev validation, return
bundle) each get their own plan.

**BATCH B1: EXTRACTION RUNS IN THE BACKGROUND** (`docs/plans/2026-10-07-batch-async-review-design.md`).
`app/batch/` (product code; the boundary test forbids `app.eval` imports)
holds a SQLite index under `SINDRI_DATA_DIR` (default `/data`), one
extraction worker thread (single process, enforced by a lock file), and the
`Runtime` that `app.main.runtime()` builds lazily. A drawing is imported into
a draft batch and queued by starting it (B2, below); the browser polls, and
`/api/documents/{id}/open` rebuilds the review from the server's journal with
a fresh writer token (latest tab wins). **The review journal is mandatory
now** — the "logging off" mode is gone and an unwritable review dir fails the
boot. Exports render from the sealed revision only. `tests/conftest.py` gives
every test its own data and review dir. **Local dev must set
`SINDRI_DATA_DIR`** (e.g. to a scratch directory): the default `/data` is
usually not writable outside the container and the app fails loudly on first
use. B2 (import), B3 (work list), B4 (mass export, retention, token) follow,
each with its own plan.

**BATCH B2: IMPORT** (`docs/plans/2026-10-07-batch-b2-import-plan.md`).
Files arrive through a chunked, resumable protocol — `POST /api/uploads`
(an unfinished upload of the same file in the same draft is resumed),
`PUT /api/uploads/{id}?offset=N` (≤ 64 MiB per request; accepted only at the
server's offset, fsynced before the index moves; a mismatch is 409 with the
true offset), `POST …/complete` (idempotent) — into a DRAFT batch
(`/api/batches`). Completion hashes the whole file and stages one document
per PDF; a ZIP is unpacked server-side (PDFs only; unsafe paths, symlinks
and non-PDFs listed as ignored, never written by name). Staging rows carry
`pages`, `oversized` (`render.effective_dpi` at `pdf_facts.EXTRACT_DPI`,
the probe's rule), `unreadable` and a live `duplicate_of` (same SHA-256 in
any batch). Include starts off for out-of-scope files and duplicates and can
never be ticked for an unreadable PDF; including an out-of-scope file stores
`allowed_out_of_scope`. **`POST /api/batches/{id}/start` is the only way a
staged drawing is queued** — `/api/upload` and `/enqueue` are gone.
`SINDRI_MIN_FREE_MB` (default 2048, `0` in tests) answers 507 below the
reserve. **Recovery runs inside `Worker.start()`, under the single-process
lock**, and removes only drawing dirs marked `.importing` that have no row
(plus week-old unfinished uploads and empty drafts). The interim UI uploads
one PDF as a batch of one through `app/static/js/upload.js` and remembers
the draft per file, so re-selecting an interrupted file resumes it; B3 adds
the staging view, folders and ZIPs in the UI.

**BATCH B3 SHIPPED: THE ROUTER, WORK LIST, STAGING VIEW AND REVIEW BAR**
(2026-10-08, `docs/plans/2026-10-08-batch-b3-ui-plan.md`). The hash scheme
moved from B1's `#doc=<id>` to the design's `#/` (work list), `#/staging/<batch>`
(staging), `#/doc/<id>` (review) — a bookmarked `#doc=` link from before this
ships is NOT rewritten and will fall back to the work list (`router.js`'s
`parseRoute` treats an unrecognised route that way on purpose). The work list
polls `GET /api/documents?since=<cursor>` every 3 s while the tab is visible,
with filters (batch, state, name search, "needs me" = ready + in_review) and
bulk move-to-front/cancel/retry/remove/export-selected (the last three are
plain per-id loops over existing guarded routes, not new server surface).
Flagged/open/unchecked are now real, persisted `document` columns
(migration 4) computed by `ReviewStore.progress()` — mirrors `state.js`'s
`progress()` exactly — and kept current from both places a review changes
(`/events`, `/seal`), with a lazy backfill in `GET /api/documents` for any
row from before this migration (NULL, never a lying zero). Re-extract is a
NEW transition (`ready` → `queued`, discarding the old proposal), refused
the moment `ReviewStore.has_events()` is true — it is not Retry, which only
ever leaves `failed`/`cancelled`. The review bar's Prev/Skip/Jump and
Finish's "next drawing" all read the SAME list the work list polls, filtered
by `reviewbar.js`'s pure `navOrder`/`nextAfterFinish` — ordering is
`list_documents`'s `ORDER BY rowid`, the true staging order, which survives
a drawing being queued (only the since-cursor filter compares `updated_at`;
sorting the LIST by it was considered and rejected as a bug, not an
imprecision — decision 8). **A hash written by `history.replaceState` does
not fire `hashchange`**, so Prev/Skip/Jump/Finish's chain-to-next and the
post-import redirect all go through `router.js`'s `navigate(url, {setUrl,
dispatch})` seam via `main.js`'s `go()`, which calls `routeFromHash` itself
instead of waiting for an event that never comes (decision 10); every other
`setHash()` call, which already updates its own screen through a direct
function call, is unchanged. The work list does a full reload every 20th
poll and after any 404 the review screen hits on a drawing it had cached,
since a deletion is invisible to the since-cursor diff (decision 11). The
two-tab banner and the lagging-journal banner are one `banner.js` state
machine; stale wins over lagging when both are true, since no retry can
succeed once another tab holds the writer. **Mass export, retention and the
access token shipped next, in B4** (below) — "export selected" in the work
list was a client-side loop until then, not the ZIP+manifest mass export the
design describes.

**BATCH B4 SHIPPED: EXPORT & OPS**
(2026-10-09, `docs/plans/2026-10-08-batch-b4-export-ops-plan.md`). A
selection, a batch, or a filtered set of finished drawings exports as one
ZIP — `POST /api/exports {document_ids}` on its own thread, never behind the
GPU queue, polled at `GET /api/exports/{id}` and downloaded from
`.../download` — laid out `<batch>/<rel folder>/<stem>.xlsx` +
`<stem>_ballooned.pdf` (Windows-safe names, `app/batch/names.py`; collisions
suffixed `" (2)"`) plus a `manifest.csv` that accounts for every drawing
asked for, including the skipped ones (`not_finished` / `failed` / `purged`
/ `export_error: <type>`, or `reopened — later changes not included` for a
reopened drawing's last sealed revision). The single-document export route
and the mass export now share ONE render path
(`app/batch/export_render.py`, moved from `app/main.py`'s original B1 code
unchanged, `app.main._render_export` now an alias), so the two are
byte-identical by construction. Export ZIPs are deleted after 24h
(rebuildable from the same selection; a download of a running or failed job
is 409, of a swept-but-done job 410). **Retention**: a background thread
(`app/batch/housekeeping.py`), started only once the extraction worker
holds its single-process lock, purges every finished, exported drawing
older than `SINDRI_RETENTION_DAYS` (default 30, `0` = off, negative refuses
the boot) — its row becomes a `purged` tombstone (410 on open/export, never
reopened, never re-exported, `/events` also refused); review records are
never touched by this. **An optional shared access token**
(`SINDRI_ACCESS_TOKEN`, unset or blank = open) gates every `/api/*` route
except `/api/auth` (how a token is supplied) and `/api/health`;
`POST /api/auth` sets an `HttpOnly`/`SameSite=Strict` cookie with no
`Secure` flag, because a plain-HTTP LAN deployment is already a supported
shape and a `Secure` cookie would silently never be sent on it. This closes
the batch/async-review project (B1-B4); HITL phase 2 (forcing, grading, dev
validation, return bundle) is next. Suite at close: **1946 passed, 2
skipped**; node 272; guard 32/0.

**REVIEW CAMPAIGN C1** (2026-10-22, `docs/plans/2026-10-21-campaign-c1-review-plan.md`).
A campaign is a batch with `batch.campaign` set (migration 6): drawings
loaded from stored dumps by `app.campaign.load` (operator bundle from
`campaign_build.py`: today's policy re-applied, balloons re-placed; picks
from `share_select`, whose `--allow-train` lifts the dev/test-only rule for
the campaign alone), reviewed in the hosted app, Approved (seal, no
export), and packed by `app.campaign.pull` into the protected root. The
loader validates every entry before its first write (dir name = 8-hex
`doc_hash`, no client value in any refusal), copies files before the row,
and re-queues a row an interrupted load left `staged`; pull writes
`<out>.partial` and renames only once `index.json` is in. Export,
re-extract and remove refuse campaign drawings on every instance, and
`SINDRI_CAMPAIGN_ONLY=1` is a positive allowlist for GETs as well as
writes — `test_policy.py` fails until a new `/api` route is classified.
The journal gained `move_target` (the anchor box, dragged by its handles),
`set_note` (bound to the drawing it was typed on, committed on blur and on
every way out) and closed reasons on edit/delete (`app/static/js/reasons.js`,
phase 2's keys; since batch 3 the card opens while editing, has an X, never holds an op back,
and a late pick swaps the still-top op via `state.replaceTop`; plain digits pick only outside
an editor, Alt+digit anywhere). Balloon and
anchor drags need 3 screen px before anything is journaled, so a click is
never graded as a correction. A table re-render now keeps the cell being
edited (`table.js`), or the keystroke after a reason prompt was lost.
**Review loop (2026-12-03, `docs/plans/2026-12-03-review-loop-design.md`):** ↓/↑ and J/K step
through the table's rows under the current filter, Enter accepts and moves on, E/F2 edits the
nominal, Delete moves on (a digit labels it, optional); balloon nudging is Alt+arrows. Rules in
`reviewloop.js` (pure, node-tested); existing ops only, so journal/replay/grading are unchanged.
**Every review key is gated on `ui.reviewKeysBlocked()`** (review screen shown, `#review-bar-nav`,
AND no help modal, Ctrl+K palette or region-removal card), and undo/redo on
`reviewScreenActive()`: leaving a drawing does NOT clear `state.rows` or the undo stack, and
before the gate Enter / Ctrl+Z on the work list journaled on the hidden drawing
(`tests/browser/test_review_loop.py` pins both).
**Manual balloon order (2026-12-03):** the `#` cell is typeable and a row's grip drags it;
both journal `set_order {id, after}` ("directly after `after`, null = first", relative so a later
add/delete cannot change an earlier move). `state.orderMoves` is applied by `renumber()` on top of
the spiral (`reorder.js`, pure, node-tested); replay accepts it as a no-op because `pos` is derived
and never compared, so the sealed rows' numbers (the client's) are what exports render. Also that
day: Tab/Shift+Tab step cells (`stepCell`), the characteristic menu shows GD&T symbols
(`CHAR_SYMBOLS`, display only), a handle press beats the Add tool (`grabsAnchor`), and a row's "?"
button reopens the reason card while its edit is still unexplained and top of the undo stack.
**Scan tool (2026-12-03):** `app/pipeline/scan_text.py` adapts a manual scan's OCR text AROUND the measured
`parse_value` (glyph look-alikes, the GD&T hint, counts, MIN/MAX) instead of changing it; a count or MIN/MAX
word rides in the NOMINAL as printed ("R6 (2x)", "18 MIN", operator decision, the export has no column for
it) while the tolerance columns keep the client's MIN/MAX rule. `raw_text` keeps the reader's untouched text,
shown in the table's Read column, whose click copies it into the nominal. `OCR_BACKEND=paddle` is an opt-in
experiment (`requirements-paddle.txt`, `paddle_check.py`); it needs `enable_mkldnn=False` or Paddle 3.3's
oneDNN path raises on every read, which `rotation_read` hides as an empty read. Auto-detected rows are unchanged.
**Journal events added after C1** (`docs/plans/2026-10-28-review-ux-and-scan-logging-plan.md`):
`flag` (Move to Review: a persistent manual flag, `needs_review` + reason `manual`,
blocks Approve; Move to OK is the existing `accept`), the delete reason
`empty_extraction`, and `scan_read`, the one LOG-ONLY event: every scan-rectangle
attempt (empty, failed, or undone) is logged, never retracted (`net_events` refuses),
ignored by replay, skipped on reload (`journal.LOG_ONLY_TYPES`). The grader derives
each scan's outcome from what the reviewer did next (digest `scans`, counts only) and
splits manual adds into scan-added and typed. `scan_read` may carry a log-only `rotation`
(the angle `/api/read_region` read the rectangle at, `app/pipeline/rotation_read.py`). Grading is plan C2. VPS runbook: `docs/deploy/vps.md`; `campaign_ops.sh` (operator-only,
refuses an agent session) runs the same campaign-only app locally (`local-up`) and moves
the same bundle to the VPS later (`vps-init|load|update|pull`). Newest state and next
steps: `docs/plans/2026-10-28-session-handoff.md`. The page starts
`body.health-pending`, which hides the campaign-only chrome (and refuses a
dropped file) until `/api/health` answers, retrying every 5 s, so a cold
server never flashes Import at the client.

**REVIEW CAMPAIGN C2: GRADING** (2026-10-22, `docs/plans/2026-10-22-campaign-c2-grading-plan.md`).
`score --reviewer-grade <pull tar> --gold <the --originals gold dir>
--manifest <share_select manifest> --name <name> --out <protected
root>/reports/<name>.grade.json --grade-out docs/eval/<name>-grade.json`
reads the pull tar in place and grades CLIENT-PRIMARY: the sealed revision
is the truth (`app/review/grading.py`, product code so HITL phase 3 reuses
it), and each proposed row is `confirmed` / `edited` (per field, with the
reviewer's closed-vocabulary reason) / `phantom` / a `suggestion_*` grade,
plus the client's manual adds as `missed` and bubble/anchor placement in mm
via the header's `render_scale`. Gold is a CROSS-CHECK only, matched with
the scorer's own matcher, and **never flips a grade**; it refuses (fixed
word) on a frame mismatch, which is why `--gold` must be the `--originals`
ingest. A drawing whose replay does not reproduce its seal is ungradable,
never graded. **The report holds client values and notes**: it may only be
written inside the protected root, named `*.grade.json`, never over a file
lacking its `campaign-grade-report` kind marker, never through a symlink.
**The digest is the agent's view**: counts, salted hashes and closed words
only (notes as a count, keys namespaced like every digest), kind
`campaign-grade-digest`, committed under `docs/eval/`. Read its numbers by
what they are named for: pooled metrics are reweighted to `manifest.pool`
(the selection's great:problem mix, not the pick's) and say why when they
are unmeasured (`pooled_unmeasured`); `recall_*_vs_client_known` are UPPER
bounds (the client's adds are what they bothered to add); review time is a
LOWER bound (the sealed journal is compacted); `precision` and
`unflagged_precision` count SILENT confirmations as correct (approval only
needs the flagged rows resolved), so they are upper bounds — quote them with
`precision_explicit_only` / `unflagged_precision_explicit_only`, the matching
lower bounds, and the `confirmed_explicit`/`confirmed_silent` split. Every
ratio's counts are in the digest (`flagged`, `flagged_wrong`,
`unflagged_{confirmed,edited,phantom}`) and checked to partition the graded
balloons. The count line ends `gold=<joined>/<approved>`; gold asked for but
joined to NO approved drawing (wrong salt, or `--gold` not the `--originals`
ingest) is the problem `gold_none_joined`. Exit 3 = written but does not
reconcile (`reconcile_problems`). `runner campaign-deck` (§1) is the
operator's drill-down over the report. `tests/eval/test_campaign_c2_seam.py`
runs builder → loader → worker → real store/seal → pull → grader → CLI →
deck examples on records the real code wrote; if it breaks, a seam drifted.
**H2 + H3 (2026-10-29, merged at `5028931`).** `ingest` records
`provenance["originals_space"]` (outside `gold_hash`); `gold_cross_check` returns
`gold_not_originals` and `score --reviewer-grade` refuses by a fixed sentence for gold
without it, **so every gold dir ingested before this must be re-ingested with
`--originals` before the pilot is graded.** `ensure_salt` no longer mints: a missing
salt raises `SaltMissing` (one fixed `ERROR: no doc-id salt ...` line, exit 1) unless
`SINDRI_ALLOW_NEW_SALT=1`; only `predict`/`verify` (the GPU container) use an in-memory
`Anonymizer.ephemeral()`. `tests/conftest.py` sets a fixed env salt for every test.
**H4-H9 + H8 (2026-11-05, merged at `acacd2d` / `7b61c23`,
`docs/plans/2026-11-05-h4-h9-hardening-note.md`).** `SINDRI_CAMPAIGN_ONLY` now 404s
non-campaign document/image/session/batch ids and filters the list routes;
`read_region` is rate-limited per session (`SINDRI_READ_REGION_PER_MIN`, default 30,
campaign instances only). Sealed revisions carry `raw_timing` + `approve_t_ms` (review
time is still a lower bound). `app/eval/digest_scan.py` scans every committed
`*-grade.json`. Any explicit `--split` next to `--reviewer-grade` is refused (score's
`--split` defaults to `None`, read as dev). Real-browser UI tests live in
`tests/browser/` and skip without Playwright or a Chromium build (`SINDRI_CHROMIUM`).
**RUNNER OUTPUT FLAGS ARE HARDENED (H1, 2026-10-27,
`docs/plans/2026-10-23-runner-output-hardening-{design,plan}.md`, §8 "As built").**
The guard allowlists runner subcommands by SHAPE, so the CLI itself refuses bad
output paths (`app/eval/outputs.py`, one writer: atomic `.partial` + `os.replace`).
Class A, the counts-only digests (`summary`/`compare`/`--policy-out`/`--gentol-out`/
`--phantom-out`/`--drop-out`/`review-tally --out`): `.json`, outside every protected
root, no `.git`/`.claude` component, and an existing file is replaced ONLY if it
carries the digest's own leading `"kind"` marker — **a digest already in `docs/eval/`
has no marker, so delete it before regenerating it.** Class B, client-value files:
direct children of the root's `reports/` (`score --out`, marked `run-report`; the
review deck; the C2 grading report) or `meta/` (`split`, `variants`: never
overwritten, the split is frozen). Class C, directories (`predict`/`verify` →
`runs/<name>`, `ingest` → `gold` or `gold/<name>`): absent, empty, or ours (marker, or
legacy dump names), `_work` allowed, no links, no hardlinked files. With no protected
roots configured (GPU container, CI) only the "inside the root" rule is skipped; an
explicit `SINDRI_PROTECTED_PATHS` that names no regular file fails closed. `main`
prints a fixed sentence plus the exception TYPE for any input-read failure, never the
exception text (it used to echo client file content). `tests/eval/
test_runner_output_exploits.py` probes every flag; its completeness test fails when a
new `--*out` flag is added without a probe. **Known limits:** the check-to-write
race on parent dirs and `_work` (agent-only threat model); re-ingest over a populated
gold dir is allowed. **The guard's sanctioned shape was tightened too (2026-10-27,
`docs/plans/2026-10-27-guard-runner-shape-tightening-plan.md`; guard self-test now 41
cases):** the interpreter must be a bare `python`/`python3`, `/usr/{,local/}bin/python3`
or the repo's `.venv/bin/python`; the setup script only `setup_client_data.py`,
`./setup_client_data.py` or the repo's own path; and the hook payload's cwd and any
`cd` target must be inside the repo, because `python -m` imports from the cwd first
(the Bash tool's cwd persists between calls). An agent-written `python`, setup script
or scratch directory used to run as "the reviewed CLI" and bypass every CLI check.
**Inherent limit:** an agent can still edit `app/eval/*.py` inside the repo and run
that; the defences there are code review, the pre-commit hook and the operator.

**`read-lora-v1` IS NOW HARMFUL UNDER THE SHIPPED POLICY — deployment CLOSED**
(2026-10-05, `docs/plans/2026-10-05-read-adapter-repricing-result.md`;
DERIVED, `--reapply-policy` on stored dev dumps, pad 6). The scoped adapter's
old −3.40 / −2.47 became **+3.33 (NF4) and +4.27 (vLLM)**, both significant,
0/6 weightings, auto-accept precision 0.75 → 0.66. Mechanism, reconciling
exactly: the adapter fills missing tolerances with plausible wrong ones, so
`no_tolerance` stops firing and those rows go from flagged to silently wrong
(`flagged_error` −20/−23, `escaped_error` +13/+14). **A flag rule keyed on a
field being ABSENT is defeated by any model change that fills the field, right
or wrong. Price every read-stage arm under the active rules.** Side findings:
NF4's serving overhead is now +0.20 (was +3.53); the unscoped / merged shape
costs +17.20, and `contained_duplicate` absorbs none of its +183 false
detections. **A merged checkpoint cannot keep read/detect scoping**: it has no
base weights for `detect_regions`.

**AUTO-ACCEPT PRECISION IS THE GUARD REVIEW COST LACKS.** flag=1 < escaped=5
means flagging more always lowers cost — flagging every matched row cost 223 vs
406 on dev and automates nothing. The digest's `auto_accept` (`precision` =
correct / (correct + escaped_error), `rate` = correct / n_gold) and
`experiment.verdict`'s two guards (precision must not fall, rate must not fall
> 0.02) catch it; precision alone cannot see RANDOM flagging, the rate can.

**`score --policy-check` prices a flag/drop rule EXACTLY in CPU seconds**
(`app/eval/policy_check.py`): it applies the rule to stored dumps and
re-scores, matching included, against a LOW_CONF-normalised base. It refuses
dumps that already carry active rules. `score --reapply-policy`
(`app/eval/reapply.py`) scores stored dumps as today's post-read code would —
re-parse, re-derived flags, active rules — and marks the report and digest
`reapplied_policy`, i.e. DERIVED. **`false_diagnosis`** in the digest
partitions false detections (sibling of `missed_diagnosis`): duplicates of a
match are only 7-11% of them; the bulk sits near gold that paired elsewhere
(45-61%) or far from any gold (21-46%) — unballooned callout-like text no
gold-free rule reaches.

**On a NEW MACHINE, run `./install-hooks.sh` before your first commit.** The
client-data pre-commit guard is versioned in `hooks/` and wired up by that
script; it used to live only in `.git/hooks`, which git neither clones nor
tracks, so a fresh checkout had no guard and nothing said so. Three more things
live outside the repo and are listed in §1 of the handoff — the protected-roots
file, the agent's Bash guard, and **`~/.claude/sindri-doc-salt`, which must be
copied by hand and never committed**: a different salt silently stops every
hashed id in `docs/eval/` from joining to what is already published.

**Scope policy (2026-09-09): single-sheet drawings at a size the renderer
handles at full resolution** — `score --max-pages 1 --dpi 300
--exclude-clamped`. Both OFF by default, so pre-policy numbers keep their
meaning, and `_check_comparable` refuses a scoped report against an unscoped
one. It keeps 15 of 20 dev documents. Under it, production is **133.93**, recall
**0.7170**, missed **28.3%**, silent-wrong **22.8%**.

Suite: see §6 for the current count (the 1946 that stood here was the
2026-10-09 figure; §6 says 2996 collected as of 2026-11-21), with skips that need
`RUN_GPU_TESTS=1` on a GPU host or Playwright for `tests/browser/`. **`tesseract` is a device
prerequisite** — without the binary six tests fail as `TesseractNotFoundError`
and read as broken code. `SCHEMA_VERSION` = 1 — do not bump it. Split frozen
at `6d174d5e4f1b9228` — do not regenerate it.

**THE HYBRID ARM IS MEASURED AND LOST, and its finding is the biggest of the
campaign** (2026-09-11, `docs/plans/2026-09-11-hybrid-arm-result.md`;
prediction registered beforehand in `2026-09-09-hybrid-arm-prediction.md`).
32B localising + 72B transcribing: **173.93, +40.00**, ci95 [26.07, 56.27],
significant, **0 of 6 weightings better**, robust.

**BOX FRAMING DOMINATES READ ACCURACY, BY ~5x OVER THE READER'S WEIGHTS.** Hold
the reader and change the boxes: `field_acc` 0.4798 -> **0.2739** (-0.206). Hold
the boxes and change the reader (32B -> 72B): **+0.013**. The best reader change
ever measured on fixed boxes, `read-lora-v1`, is +0.039. And the boxes are in
the right PLACE -- `misplaced_matches` 19.7% vs 19.9% -- so this is framing, not
the matcher pairing gold with distant junk. `misplaced_matches` is the aggregate
that settles that question; read it before proposing any box-related arm.

**A better reader on bad boxes is HARMFUL**: 32B -> 72B on the same crops moved
8 rows out of `flagged_error` and 5 into `escaped_error`, because the stronger
model is more confident on a crop it is misreading. It removes the warning
without fixing the value.

**So the 32B's recall advantage is recall of BOXES, not of values.** It finds 18
more gold rows and delivers **41 fewer fully-correct ones**, while shipping 34
more silent errors -- a failure on the product goal that no reweighting can
rescue. Never quote "recall 0.7749 vs 0.7170" as a quality improvement.

**THE CROP ARM WON, and it is the campaign's first FREE win** (2026-09-15,
`docs/plans/2026-09-15-crop-context-arm-result.md`). `SINDRI_CROP_PAD` 6 -> 24
px: **131.87 against 133.93**, better under **6 of 6** weightings, `field_acc`
0.4798 -> **0.5291**. That **+0.049 is larger than `read-lora-v1`'s +0.039**,
which needs a trained adapter, an NF4 base costing +6.35 to serve, and a
deployment route blocked three failures deep. This is a constant.

**Cleanest single-variable arm in the campaign**: detection came back
BIT-IDENTICAL — `n_pred` 569, `missed` 88, `false_detection` 346, `pred_kinds`,
`matched_by_pred_kind` and `missed_diagnosis` all term for term — where even
`loraread`'s gate moved `false_detection` by one. The whole delta is **7 silent
errors converted for 4 extra flags**, reconciling exactly to `5(-7) + 1(+4) =
-31`, ÷15.

**The registered mechanism was the smaller half.** Of the 11 rows that became
fully correct, ~4 are tolerance-only; the rest were wrong in other fields, and
`wrong:nominal`, `wrong:char_type` and all-four-wrong all fell too. The crop was
starving the reader of context generally. **Together with the hybrid this is the
campaign's central finding: the INPUT to the read holds the remaining quality,
not the model doing the reading** — degrading the boxes costs -0.206, improving
what the reader sees of the same boxes buys +0.049.

**SHIPPED 2026-09-16: `_CROP_PAD` is 24.** The dose response settled it and the
curve is **peaked** — `cropctx48` (pad 48) reads MORE accurately and costs MORE:
132.73 with `field_acc` 0.5426 and `escaped_rate` 0.2154, against pad 24's
131.87 / 0.5291 / 0.2058. Three rows moved into fully-correct and three into
`escaped_error` between the doses, and a silent error is worth 5 where the flag
it displaced was worth 1. **The hybrid's finding from the other side: extra
context makes the reader more confident, and on a row it is still misreading,
confidence removes the warning without fixing the value.** Do not test 96.

**`active_crop_knobs` compares against a FROZEN `_BASELINE_CROP_KNOBS` of
6/40/3.0, not against the current default** — so a run at today's shipped 24
records its knobs out loud, and `SINDRI_CROP_PAD=6` still reproduces every
pre-2026-09-16 dump config and all. Comparing against the default instead would
make a pad-24 run look identical in `RunConfig` to every pad-6 dump on disk and
`_reusable_dump` would reuse them straight across the change.

**THE REGISTERED DECISION RULE FOR THAT DOSE WAS WRONG, and it is the lesson.**
It said "`field_acc` up AND `misplaced_matches` <= 46 -> take 48". **Both
conditions held** and 48 is the worse setting. The rule failed because
`misplaced_matches` never moved at all (42 at both doses) while the real damage
landed in the flagged/silent split, which the rule never looked at. Second
registered gate in three arms whose PREMISE was the flawed part.
**A damage counter must be one the treatment can actually move — check it
responded to the PREVIOUS dose before registering it.** `misplaced_matches` was
already flat at 44 -> 42, so the evidence was on the table beforehand.

**THE LARGEST REMAINING READ DEFICIT IS TALL BOXES** (2026-09-16,
`docs/plans/2026-09-16-crop-height-diagnostic.md`). **126 of 223 matched rows
(56.5%) are boxes >=80 px tall and they read at 0.3968**, against 0.5909 for the
40-80 px band. At 300 dpi 80 px is 6.8 mm, so these span more than one line — a
nominal with stacked tolerances, a multi-cell GD&T frame, or a swallowed
neighbour.

**And the crop-pad win was almost entirely theirs**: `>=80` went 0.3968 ->
0.4724 -> 0.4921 across pads 6/24/48 (**+0.095**) while 40-80 moved +0.011.
**That says WHICH WAY tall boxes are wrong — they are CLIPPED, not
over-filled**, because more context helps them monotonically and was still
helping at 48. It also explains the dose response: the optimum differs by box
height and a single global pad splits the difference.

**The lead is a HEIGHT-DEPENDENT pad**, and its damage counter is `escaped_error`
(71 -> 64 -> 67 across the three pads — responsive, unlike `misplaced_matches`
which was flat at 44 -> 42 -> 42 and is disqualified by §4). Still missing: the
80 px threshold is a bucket boundary, not a measured knee — one more GPU-free
re-score with finer boundaries would place it.

**15% OF ROWS PRODUCE 41% OF THE SILENT ERRORS, AND THEY ARE WRONG BY
CONSTRUCTION** (2026-09-17, `docs/plans/2026-09-17-read-accuracy-by-kind.md`).
`read_accuracy_by_kind` on the shipped config: `dimension` 189 rows at **0.6085**,
`gdt` 17 at **0.1765**, and `theoretical` (9), `surface` (4), `note` (4) at
**exactly 0.0000**. The 34 non-dimension rows are 15.2% of matched and carry 26
of the 64 escaped errors — **3 to 5x more likely to ship silently wrong per
row**. `dimension` alone reads at 0.6085 against the 0.5291 headline, so a sixth
of the corpus was dragging the whole number down.

**THE LABELLING COLLISION WAS REAL AND FIXING IT IS WORTH EXACTLY ZERO**
(2026-09-22, `docs/plans/2026-09-22-theoretical-parser-result.md`). An earlier
note here read "It is a labelling collision, not a read failure"; that is
**refuted, and it was the premise of a whole arm.** The collision is exactly as
diagnosed — `gold -> Theoretical` totals **exactly 9**, `gold -> Note` exactly
4, `parser.parse_value` set `char_type = THEORETICAL` unconditionally for
`hint == "theoretical"`, `char_type_equal` is strict equality, **gold's
vocabulary has no "Theoretical"**, so those rows could never score correct. It
was fixed, priced with `--reparse-check`, and the bound came back
**`would_fix 0, would_break 0`**. Reverted at `89e0375`.

**It was MASKING a second fault, not standing in for one.** `identical` fell
223 -> 214, exactly the 9 rows and no others, so the edit reached everything it
aimed at; none flipped to correct because a `char_type` fix only pays when
`nominal` and both tolerances already agree, and on these rows they do not.
**A correctness fix pays only when it is the LAST fault on the row** — the
`r3-tallpad` lesson from the other direction, and neither `read_accuracy_by_kind`
(0.0000) nor the escaped share (8 of 9) could tell "wrong for one reason" from
"wrong for two". Do not re-propose a char_type fix for this bucket.

**`read_accuracy_by_kind.wrong_fields` now answers that question up front**
(`5262672`): the signature histogram of each kind's wrong rows. `theoretical`
has **0** char_type-only rows, 7 of 9 wrong in all four fields, and 86% of its
predictions are false detections. It is a detection-quality bucket and was
never parser-reachable. **`gdt` has 8 of 14 wrong rows wrong in `char_type`
ONLY, at least 5 of them escaped: at least −1.67 at today's weights, the size of
the crop win, with no GPU.** It is the next lead. Which SIDE is wrong is
undetermined (gold labels with no recognised word vs `_gdt_type`'s `Flatness`
default); see §5 of `docs/plans/2026-09-22-theoretical-parser-result.md`.
**Read `wrong_fields` before proposing any fix to a kind.**

**The prediction side is now settled: all 8 are GUESSES.** `char_type_only_confusion`
says every one was predicted Flatness, and `--reparse-check`'s
`gdt_char_type_only` says **0 of 8** transcriptions hold a symbol the parser
knows — so every Flatness is `_gdt_type`'s default. Gold side: 3 labels the
scorer reads as Position/Parallelism, 5 it reads as nothing. **What decides the
fix is an OPERATOR review** (dropped symbol vs unmapped look-alike, and what the
5 labels mean). It is a **local review app** (2026-09-25,
`docs/plans/2026-09-25-gdt-review-ui-design.md`): `score --review-deck` writes
the deck, the operator runs `review-serve` and answers one screen per row with
drawing crops, and Finish writes the tally. The decision table is registered in
`docs/plans/2026-09-22-gdt-review.md`. **The deck holds client text: an agent
never reads it, and the guard blocks every file route to it.**

**DONE 2026-09-25, and the probe overturned the review's headline**
(`docs/plans/2026-09-25-gdt-review-result.md`). The tally said the reader
transcribes every symbol and 4 rows were parser-fixable. A closed-vocabulary
probe (`vocab_probe`, in `score --reparse-check`, per deck row) showed the
characteristic's symbol is ABSENT from at least 6 of 8 transcriptions —
nothing before the value on 3, only the Ø zone sign on 3 — so it is a
read-stage majority and **there is no profile-symbol parser arm**. What it
exposed instead: `_gdt_type` defaulted Ø-zone frames to Flatness, which never
has a cylindrical zone. **`49f0629` defaults them to Position: would_fix 2
(exactly the two rows registered, both escaped), would_break 0 → kept, −0.67
review cost on dev, DERIVED from the re-parse** (131.87 → 131.20, field_acc
0.5381, escaped_rate 0.1994); quote it as derived until a predict run scores
it. **Lesson: cross-check operator answers against a closed-vocabulary probe
before acting on them, and write review questions that name the known traps
(Ø is usually the zone sign; stacked frames carry two characteristics).**

**These are now TWO separate closed dead ends, and they close for different
reasons.** §3's synonym-map entry is about GOLD's vocabulary and closed because
the map was matching the wrong way. This one is the PREDICTION side and closed
because the rows have a second fault. What §3 still points at as live is
neither: the symmetric `Diameter <-> Distance` confusion over a leading Ø, 11
each way, which is a read-stage fault and Rung 3's target.

**`app/eval/reparse.py` prices a parser change in CPU SECONDS** from dumps
already on disk — `score --reparse-check`, with `would_fix - would_break` as the
bound. Use it before any parser arm; it has now closed one for free. **Read the
gate first**: `identical == n_pairs` on an UNMODIFIED parser, or the
reconstruction is broken and no bound means anything. It held exactly (223/223)
on 2026-09-22.

**But it prices the PREDICTION path only, and a parser edit moves two paths.**
`targets.render_target` verifies through `parse_value` under the same hint
(`_verified`), so a parser change also decides which gold rows are renderable as
TRAINING targets — which `reparse.py` never re-parses and cannot see. A zero
bound does not mean "this change does nothing". Measure the target path on its
own terms: `UnrenderableRow("not_round_tripping")` counts on a train-split
build, with and without.

**THE WORST CROP-HEIGHT BAND IS A KIND EFFECT, NOT A HEIGHT ONE** (2026-09-17).
`read_accuracy_by_crop_height` now reports composition, and `80-120` px — the
worst band on the page at 0.242, which no pad could touch — is the ONLY mixed
band: **61% non-dimension** (gdt 8, theoretical 7, surface 3, note 2 of 33)
against 91-97% dimension in every other band. 80-120 px is simply the size of a
GD&T frame or a surface-finish symbol. **The registered hypothesis that `>=200`
recovers because those are gdt/note boxes on their own prompts is REFUTED** —
that band is 28 of 29 plain `dimension`, reading at 0.586 and insensitive to
every pad tried.

**Field accuracy BY KIND is now reported** (`read_accuracy_by_kind`, built
2026-09-17, and since 2026-09-22 with `wrong_fields` per kind). It is what
routed the `theoretical` arm, and then what explained why that arm was worth
zero.

**THE TEST SPLIT IS MEASURED, AND DEV WAS OPTIMISTIC BY +31.25**
(2026-09-15, `docs/plans/2026-09-15-test-split-result.md`). Production's exact
configuration on the frozen test split: **165.18** against dev's 133.93, recall
**0.6301** against 0.7170, `field_acc` **0.3804** against 0.4798, missed
**37.0%** against 28.3%. **Quote the product as a RANGE — ~134 on typical
single-sheet drawings, ~165 on structurally atypical ones — never the dev number
alone.**

**But read the caveats before repeating the 165.** It is 11 documents, it is NOT
a comparison (different doc set, so no `ci95`), and **the test split is
deliberately adversarial rather than a sample**: `splits.py` forces the
structurally atypical `variants` into it, and 6 of its 19 predicted documents
are multi-page (32%) against 1 of 20 in dev and 8 of 99 corpus-wide. The 11 that
survived the policy carry 28% more gold values per document than dev's 15.

**About a THIRD of the dev/test gap is an artefact of how unlocated gold is
priced** — an earlier note here said "over half"; that estimate was made before
the denominator existed and is superseded. `missed_unlocated` is **31 of 292
test gold rows against 11 of 311 on dev**, at `w=10` each, and on located gold
only the recall gap narrows from 0.087 to **0.038**.

**The mechanism, measured 2026-09-15: value matching rescues 1 unlocated row in
12** (0 on the NF4/vLLM arms). That does NOT argue for excluding them. An
unlocated row is not unreachable — the characteristic is still printed on the
drawing, and an exact nominal match costs 0.0 in `matching.py`, cheaper than any
geometric pair, so a correctly-read row WOULD pair. Eleven of twelve failing
means the pipeline did not produce those values, which is a real miss.

**What IS a distortion is the price.** A misread on a LOCATED row pairs
geometrically and costs 5 as an escaped error; the identical misread on an
unlocated row cannot pair and costs 10 as a miss. So unlocated gold converts
read failures into misses at double weight. Bounding it by charging those rows
at `w=5`: dev 133.93 → 130.27, test 165.18 → 151.09, gap −31.25 → **−20.8**.

**GOLD COVERAGE, measured corpus-wide 2026-09-15** (`ingest --summary` to a
throwaway `--out`): gold is **100 documents / 3594 sheet rows / 3103 balloons**.
**621 rows have no usable position, and the decomposition is exact: 491 with no
balloon at all + 130 whose balloon is on a later page.** By kind: `note` 401,
**`dimension` 201**, unknown 19 — and only the dimension bucket is scored, so
**201 of 2489 scored gold rows (8.1%)** have no position. **Dev's 3.5% is less
than half the corpus rate and test's 10.6% is close to it, so DEV is the outlier
on this axis.** `pdf_only_total` is 0: every balloon has a sheet row, so the
client balloons a strict SUBSET of what they inspect — `unlocated_char_types`
lists real dimensional characteristics among the unballooned (Abstand 42,
Distance 26, Diameter 11). **`recovered_by_cv_total: 0` means NOT ATTEMPTED** —
it is gated on `ingest --cv`. The digest's new `gold_coverage` key
(`unlocated_gold`, `carried_by_value`, `not_measured`) says how many of those
rows `matching.py` pairs by value anyway; it is a SIBLING of `missed_diagnosis`
because those three buckets must keep partitioning `missed`. **Re-score any run
to populate it — old reports report `not_measured`, never 0.**

**What is NOT explained away: `field_acc` 0.4798 -> 0.3804**, computed on
matched rows only, so unlocated gold cannot touch it. A 21% relative drop in
read quality on unfamiliar templates — and exactly what the crop/hybrid finding
predicts, since an unfamiliar layout yields a worse crop without the model being
any worse at reading.

**Every future arm's headline must say which split it is from.** The dev number
is not wrong; it answers a narrower question than a reader assumes.

**The read crop is a recorded knob** (`SINDRI_CROP_PAD` / `SINDRI_CROP_MIN_H` /
`SINDRI_CROP_MAX_UPSCALE`, `extract.active_crop_knobs`). All three keys are
recorded or none, relative to the frozen baseline above. `app/train/dataset.py`
resolves the SAME knob — a training crop that differs from an inference crop is
the failure its docstring exists to prevent. **`_MIN_CROP_H` (40),
`_MAX_UPSCALE` (3.0) and `boxes.tighten_to_ink`'s own `pad=3` are still
untested**, and each is a separate variable. **They also cannot be PROPOSED
until the digest's `read_accuracy_by_crop_height` has numbers in it** — it is
the bucket §2 and §4 require, it is GPU-free, and if short crops are not
over-represented among wrong rows it closes the whole family for nothing.
Re-score any run to populate it; older reports say `not_measured`.

**What runs next and why, including what was rejected:**
`docs/plans/2026-09-14-next-steps-decision.md`.

Rung-0 baseline (dev split, 20 docs), the current reference:
`mean_review_cost=173.05 micro_recall=0.646 micro_precision=0.371`,
`field_acc=0.3799`, `escaped_rate=0.2600`,
`missed=169 (contended 82 / isolated 74 / unlocated 13)`, `false_detection=522`.

**It was 174.30 / 0.3636 until 2026-09-02**, when a char_type scoring bug was
fixed (see §3's note on the synonym map). Same dumps, corrected scoring; every
arm was re-scored the same way and **no verdict flipped**. Numbers quoted from
before that date are one policy behind — check the date before comparing.

An older `245.30 / 0.350` appears in git history and in `docs/eval/render150-*`.
That number was measuring a coordinate bug, not the model. Do not quote it as the
baseline.

**Rung 1 and Rung 2 are closed: seven arms, seven losses.** Every detection knob
and both prompt levers were tested and all lost — and neither prompt arm moved the
bucket it targeted. Treat the committed configuration as tuned, and do not propose
another knob or prompt without a mechanism that predicts which bucket moves and
why. Evidence: `docs/plans/2026-08-21-direction-run-findings.md` (detection) and
`docs/plans/2026-08-24-rung2-reading-quality.md` (prompts, plus the Phase A
diagnostics that route the residual).

**Rung 3 WON on its second arm — the first win of the campaign.**
`r3-loraread` (the adapter scoped to the read pass) vs its matched control
`r3-nf4control` (176.40): **172.00, −4.40**, `ci95 [−7.9, −1.2]` excluding zero,
better under **6 of 6** weightings, no `compare_runs` warnings. `field_acc`
0.3730 → **0.4119**, `escaped_rate` 0.2579 → **0.2096**, `escaped_error`
123 → **100**. Cost reconciles exactly: `10(+1) + 5(−23) + 2(+1) + 1(+15) = −88`,
÷20 = −4.40 — **the whole win is 23 silent errors converted for 15 extra flags.**

**But it is NOT shippable yet: 172.00 is +1.95 WORSE than the 170.05 production
serves**, because the NF4 base an adapter must be served on costs +6.35 by
itself. That is what the merge-and-requantise route (§3, `merge_lora.py`, stages
`loramerged`/`mergedcontrol`) exists to remove. Full writeup:
`docs/plans/2026-09-07-rung3-loraread-result.md`.

**The first arm, `lora72bnf4`, was void — it never tested the read stage.**
`resolve_adapter` wraps the whole model in `PeftModel`, so `detect_regions` ran
through adapted weights too and `false_detection` went 607 → 931 (+10.00
overall). `detect_regions` now generates inside `VLMBackend._base_weights()`.

**The scoping gate passed, and taught a lesson about the matcher.** `n_pred`
returned to exactly 926, with `dimension`/`gdt`/`surface`/`material` bit-identical
in both matched and false counts. But `false_detection` came back 608, not the
registered 607: **matching is not purely geometric.** `matching.py:82` gives a
`value_bonus` when a prediction's parsed `nominal` equals gold's, and
`matching.py:68-76` matches an `unlocated` gold row by value similarity ALONE, so
read text reaches the matcher through `nominal`. 25 predictions moved
`note`→`theoretical` (`extract.py:251` relabels on the READ), and one unlocated
row lost its partner. **The sound detection-identity gate is `n_pred` exact PLUS
per-kind matched/false identity on kinds not subject to read-driven relabelling.**

**The finding worth more than the verdict:** `missed_isolated` 75 → **43**. Rung
1 threw render resolution, tile size and both merge knobs at isolated misses and
this file records `isolated` as "provably untouched". The detector's WEIGHTS
move it; its knobs and prompts never did.

The read stage learned exactly what it was trained on, and **this survives the
scoping**: `dropped_tolerances` 95 → 33, `missing:*_tol` −101 combined — but
`wrong:*_tol` +88 and `spurious:*_tol` +23, close to a wash on raw counts. It
learned to always emit tolerance-SHAPED output, because `render_target` renders
an explicit `+x -y` whenever gold has one. **That is now the largest identified
read-stage fault, and it lives in the TARGETS, not the serving.** The named
`char_type` target moved only half: `Distance→Diameter` 7 → 2, but
`Diameter→Distance` unchanged at 11.

**Corpus policy (2026-09-07): score and train on single-sheet drawings only.**
`render_page` takes `page_index=0`, so gold on sheet 2 was always an
unrecoverable miss at `w=10`. Use `score --pdfs <dir> --max-pages 1`. It is OFF
by default because all four reference numbers were scored unfiltered, and
`_check_comparable` already refuses a filtered report against an unfiltered one —
so **every arm must be re-scored under the same setting before its delta means
anything.** `probe --summary` reports the policy over the WHOLE corpus —
`multi_page_docs`, `render_clamped_docs`, `supported_docs`, `excluded_docs` —
because the clamp is a pure function of page size, dpi and the pixel budget and
needs no gold. **Measured 2026-09-11 over all 99 client drawings: 75 supported
(75.8%), 19 oversized, 8 multi-page, 3 both, 24 excluded.** The OVERSIZED
exclusion is the larger one by 2.4x and every earlier statement of scope missed
it, because only `multi_page_docs` existed. The dev split is representative on
both axes (4 of 20 clamped = 20.0%; 1-2 of 20 multi-page), which is what lets
the dev numbers be quoted as the product's. `render.effective_dpi()` is the
public entry point probe asks; do not copy the budget into `app/eval`.

**Rung 3 background.** The 72B trains at 4-bit NF4 in
**38.8 GB on one H100** — gate passed. Its GPU phase is done: the dependency
change to the inference image is proven safe (AWQ reproduces the baseline to full
float precision, 20/20 deltas `0.0`), and serving on NF4 costs **+6.75** review
cost, so a LoRA served that way must recover 6.75 before reaching parity with
production. Plan: `docs/plans/2026-08-27-rung3-lora-plan.md`; design:
`docs/plans/2026-08-27-rung3-lora-design.md`.

**The data-owner decision is GRANTED** (2026-09-02): rendered target values may
be pushed to the GPU host for training. The adapter `read-lora-v1` is TRAINED
(2026-09-04) from 731 verified pairs — 645 train / 86 validation over 47 / 7
documents, r=8, best checkpoint chosen on a by-document holdout at epoch 2
(`eval_loss` 0.2951 → **0.2816** → 0.2876, so epoch 3 was already overfitting
while train loss kept falling to 0.21). Both arms are registered and running.

**Both GPU-free wins from handoff §6 are banked**, and only one paid what was
predicted:

* `review.LOW_CONF` 0.6 → 0.8: **−3.00**, exactly as derived, and now **measured**
  by a fresh predict run (`r3-awqcontrol`, 2026-09-03). The 0.6–0.8 band was 18
  matched pairs, 100% wrong, zero correct.

  **So there are two AWQ reference numbers and they differ only by this
  threshold.** `baseline-dev` = 173.05 is the pre-change scoring reference;
  **`r3-awqcontrol` = 170.05 is what current code produces**, and it is what a
  new arm must be compared against. Runs are told apart by
  `config.extra.review_low_conf`, absent on every dump predicted before
  2026-09-02. The gate result: cost −3.00 with recall, `n_pred`, `missed`,
  `false_detection`, `correct`, `field_acc` and every field aggregate
  **bit-identical**; only 15 rows moved escaped → flagged. That also
  re-confirms decoding determinism on a run taken 9.5 h later.

  The NF4 side has the same pair and passed the same way: `r3-base72bnf4` =
  179.80 is pre-change, **`r3-nf4control` = 176.40 is current code**, delta
  −3.40 over exactly 17 rows, `field_acc` 0.3730 both sides, and `micro_recall`,
  `n_pred`, `missed`, `false_detection`, `field_failures`,
  `field_failure_modes` and `char_type_confusion` all bit-identical. So BOTH
  quantisations hit a pre-registered prediction to the decimal.
* The `char_type` rows: predicted ~−4.6, **measured −1.25**. The premise was
  wrong; see §3.

## 3. Measured dead ends — do not retry these

Each was implemented, measured, and reverted or rejected. Re-deriving them costs
GPU days.

* **Render resolution / pixel budget.** 80 → 150 MP un-clamped two sheets to full
  300 dpi and changed nothing: isolated misses 251 → 252, review cost *worse*
  under all six weightings. Reverted. Also do not build tiled rendering on the
  premise that resolution recovers misses.
* **Maximum-cardinality matching.** Recovered 26 misses by destroying 27 correct
  pairings; field accuracy on matched rows fell 36.4% → 25.4% while review cost
  *fell*. Kept only as the `--assignment max_cardinality` diagnostic. Never the
  default.
* **Filtering predictions to `score_kinds`.** Would delete 61 of 308 matches that
  non-`dimension` kinds legitimately make, because gold's `dimension` bucket
  includes GD&T and surface callouts (`normalize._DIMENSION_WORDS`).
* **The `merge_adjacent` knobs, in either direction.** Break-even is 5.0 false
  detections per recovered miss (`miss=10`, `false=2`). Measured 6.50 at
  `merge_y_gap` 20→8 and 8.75 at `merge_max_lines` 2→1 — above break-even at both
  doses and *worsening* as merging is reduced, so no intermediate setting wins.
  Also: only 8 of 82 contended misses are merge artefacts, and `isolated` is
  provably untouched by merge knobs (74 in all three arms).
* **Detect tile size (`VLM_TILE=768`).** Found nothing (`n_pred` 830→833, `missed`
  *up* 2, recall *down*), moved 16 gold rows contended→isolated, and cost
  −0.0662 field accuracy on matched rows plus +0.0336 `escaped_rate` — the worst
  arm measured. Damage concentrates 12× on the render-clamped sheets. This is a
  *different* lever from the render pixel budget above; both ends of the
  resolution family are now closed.
* **The read prompt, toward callout selection** (`readcenter`, +0.90 cost,
  `field_acc` −0.0162). Detection came back bit-identical, so it was an isolated
  test of the read prompt — and its target bucket, `misread.misplaced`, was
  **provably untouched at 64 → 64**. Naming the centre callout recovered none of
  them, so those rows are not an ambiguity about *which* callout to read.
* **The detect prompt, toward tighter boxes** (`detectbox`). `experiment.py` once
  called it a WIN on a −0.25 cost delta; it is not. Not robust, `ci95` spanning
  zero, both `compare_runs` guards fired, it destroyed 18 legitimate
  `gdt`/`theoretical` matches by the `score_kinds` mechanism above, and its target
  bucket moved the **wrong way** (49 → 54). It also shows that suppressing
  non-`dimension` detections is that same dead end wearing a different hat.
  Under the corrected char_type policy it no longer has even a nominal cost win:
  **+0.75, better under 3 of 6 weightings** (was −0.25 and 4 of 6).
* **Serving a LoRA adapter on the AWQ base. Not a loss — an IMPOSSIBILITY.**
  `lora72bawq` was the "deployment question" arm: attach `read-lora-v1` to what
  production actually serves. On a clean card (`memory.used=1 MiB`) PEFT refused
  at load:

      ValueError: Target module WQLinear_GEMM(in_features=8192, out_features=8192,
      bias=True, w_bit=4, group_size=128) is not supported. Currently, only the
      following modules are supported: torch.nn.Linear, torch.nn.Embedding, ...

  autoawq replaces every `q_proj`/`k_proj`/`v_proj`/`o_proj` with
  `WQLinear_GEMM`, and PEFT can only inject into the module types listed above.
  The later `device_map contains a CPU or disk device` errors in that log are
  DOWNSTREAM: the failed first attempt still held ~40 GB, so `device_map="auto"`
  spilled to CPU and AWQ refuses that. Do not chase the device_map message.

  So the design's open question — "the mismatch's size is unknown and one arm
  measures it" — has an answer, and it is that the mismatch cannot be measured
  this way at all. Deploying a LoRA means one of: serve the NF4 base (pay the
  measured +6.35 review cost AND ~2.3x inference wall-clock), merge the adapter
  into bf16 and re-quantise to AWQ, or move to a serving stack with native LoRA
  support. All three are decisions, not experiments.

  **Route 2 is now measured and route 1 is now BUILT.** Serving NF4 + the scoped
  adapter is `r3-loraread` at 172.00 — a win over its NF4 control but still
  +1.95 worse than production. `merge_lora.py` plus the `loramerged` /
  `mergedcontrol` stages implement the merge route. Run `mergedcontrol` FIRST:
  the merged checkpoint is not one any AWQ number was measured on, so its
  zero-scale control must reproduce 170.05 before any `loramerged` delta is
  attributable to the fine-tune.
* **Swapping the DETECTOR for a cheaper model (the hybrid arm).** 32B AWQ
  localising, 72B AWQ transcribing, one checkpoint per H100: **+40.00**, 0 of 6
  weightings better, robust, and worse on the product goal regardless of
  weights (silent errors 71 -> 105 while missed fell 88 -> 70, and fully-correct
  values 107 -> 66). The detector's weights DID move the bucket they were aimed
  at -- `missed_diagnosis` contended 19 -> 10 and isolated 58 -> 49, `unlocated`
  untouched -- so the mechanism was real; the recovered rows simply arrive
  attached to boxes nothing can read. Full result and the box-framing finding:
  `docs/plans/2026-09-11-hybrid-arm-result.md`. **The registered `field_acc`
  gate tripped and the arm was still valid**: the gate assumed read quality
  follows the reader, and greedy determinism proves the reads DID run on the 72B
  (had they not, the run would be bit-identical to `r3-32bawq`; it differs in
  five taxonomy counts). Register the mechanism a gate assumes, not only its
  threshold.
* **The crop-RESOLUTION knobs (`_MIN_CROP_H`, `_MAX_UPSCALE`). Refuted without
  a GPU run** (2026-09-16, `docs/plans/2026-09-16-crop-height-diagnostic.md`),
  by the `read_accuracy_by_crop_height` aggregate built for the decision. Two
  independent reasons: only **9 of 223 matched rows (4.0%)** sit below
  `_MIN_CROP_H` at all, so the knobs cannot reach 96% of the corpus; and
  accuracy **falls** with crop height (0.71 at 28-40 px, 0.59 at 40-80, **0.40
  at >=80**), so "more pixels helps the reader" is backwards, not merely small.
  `boxes.tighten_to_ink`'s `pad=3` is not in this family — it is the same
  CONTEXT lever as `_CROP_PAD`, whose curve is already peaked.
* **The HEIGHT-DEPENDENT crop pad** (`r3-tallpad`, 2026-09-17,
  `docs/plans/2026-09-17-tall-pad-arm-result.md`). Pad 48 for boxes >=120 px,
  24 elsewhere. **132.53 against r3-cropctx's 131.87, better under 0 of 6
  weightings.** The most precisely targeted arm in the campaign — the
  `120-200` band went 0.523 -> 0.585 and **every other band came back
  bit-identical** — and it still lost. Do not re-run it, and do not try another
  pad dose: three global doses plus this one have mapped the curve and the
  lever is spent.

  **The reason it lost is worth more than the arm, and it generalises.**
  `flagged_error` and `flagged_correct` BOTH cost 1, so **fixing a read on a row
  the reviewer was already going to check saves NOTHING**. This arm fixed 6
  flagged rows (zero saving) and broke 2 unflagged ones (+5 each). Only
  converting an ESCAPED error pays, which is exactly what `read-lora-v1`'s win
  was made of. **Before proposing any read-quality change, ask which taxonomy
  bucket the fixed rows are currently in.**
* **The `char_type` bucket as a synonym-map problem.** `wrong:char_type` is the
  largest single failure mode (115 of 308 matched pairs), and the standing
  hypothesis was that gold's German labels were missing from
  `normalize.CHAR_TYPE_SYNONYMS`. Adding the obvious words (breite/höhe/tiefe/
  dicke, rundheit, parallelität) moved **exactly nothing** — a re-score was
  byte-identical. The real fault was that the map matched the WHOLE label while
  `char_type_kind` matches on word containment, so compound gold labels
  ("Diameter MIN") were admitted to scoring by one function and judged unequal by
  the other. Fixing that is worth **−1.25, not the ~−4.6 the handoff estimated**:
  it corrects 16 of the 115 rows, of which only 5 were wrong in `char_type` ALONE
  and so became fully correct. **Do not propose more synonym entries.** The
  residual is real: `Diameter→Distance` 11 and `Distance→Diameter` 11, a
  symmetric confusion over the leading Ø that `parser.py` infers Diameter from —
  a read-stage fault, which is Rung 3's target. `char_type_confusion` in the
  digest is the aggregate that settles this; read it before touching the map.
* **Classifying boxed (`theoretical`) callouts from their text instead of
  emitting `THEORETICAL`** (`874771c`, reverted `89e0375`, 2026-09-22,
  `docs/plans/2026-09-22-theoretical-parser-result.md`). The defect it removed
  was real and the edit was surgical — `identical` 223 -> 214, exactly the 9
  boxed rows, `would_break 0` — and the bound is **`would_fix 0`**. Those rows
  are wrong in their VALUES as well, so unblocking the `char_type` comparison
  exposes them to scoring and they stay wrong. **Cheapest closed arm in the
  campaign: two CPU-second re-scores, no GPU.** The commit stays in history
  because it also made boxed gold rows renderable as TRAINING targets, which the
  bound cannot price — cherry-pick it back if an adapter ever needs them.
* **Flag/drop rules that failed the policy arms** (2026-09-25,
  `docs/plans/2026-09-25-policy-arms-result.md` §2; each priced exactly on
  train/dev/test). Flags: `tall_box` (cost −7 to −11 but flags 15-61 correct
  rows — auto-accept rate −0.05), `diameter_sign` (rate −0.03/−0.04),
  `asymmetric_tol` (precision falls on train and dev), `multiline` (never fires
  — the reader emits no newlines), `gdt_guessed` (passes, but a strict subset
  of `nondim_kind`). Drops: `empty_read` and `no_digit` (they hit matched
  flagged rows — recall), `note_kind` and `theoretical_kind` (recall on
  train/test; on dev a re-pairing made a row escape — cost alone said −5.3),
  `repeated_value_nearby` (4/6 weightings on train, fails test),
  `theoretical_no_nominal` (precision; re-priced and KEPT as stage 3 on
  2026-11-28 under B1's keep rule, which fires on flagged rows — see §2).
  **Do not re-propose a kind-drop:** it
  is the closed `score_kinds` family again, now measured rule by rule.
* **OCR (tesseract) proposals for isolated misses** (2026-09-26, result doc
  §7). CPU feasibility gate: an OCR proposal lands in the match gate of only
  **6 of 58** isolated misses (registered GO ≥ 12, expected 15-30), against 253
  proposals far from any gold. Even a perfect verifier caps at ≈ −3.6/doc.
  Built and reverted; the misses the VLM makes are misses tesseract makes too.
  Isolated misses stay a detector-WEIGHTS problem (Rung 3: 75 → 43).
* **PaddleOCR as a second reader on the detector's boxes (arm A)** (2026-12-03,
  `docs/plans/2026-12-03-paddle-second-read-result.md`, DERIVED, all gates pass).
  On the same crops Paddle is fully right 28.7% / 36.2% / 24.8% (train/dev/test)
  against the VLM's 47.8% / 48.3% / 33.9%; pre-filling flagged rows would fix 7 and
  break 75 on train, a disagreement flag costs rate −0.065 and delivered precision.
  All three registered uses rejected. **But this measured Paddle under the VLM's
  read conditions** (crop padded by the VLM's tuned 6/24 px, upright/±90 only, no
  scan-text adaptation): Paddle returns every text line in its crop, so padding pulls
  in neighbours, and the operator confirmed padding is the largest quality loss. It
  does NOT show Paddle reads worse than the VLM; arm A2 (tight box, two-pass, line
  selection; same registration doc) measures Paddle read as the scan tool reads it.
  **Arm A2 (2026-12-04, result §4b): also REJECTED, all gates pass.** Train fully right
  tight 19.1% / twopass 18.6% / lineselect 15.4% vs VLM 47.8%; Use 1 fix/break 5/143,
  6/133, 4/149. Vertical callouts (38% of pairs) collapse to 2-12% because
  `read_best_rotation` stops on a plausible upright misread (arm A forced ±90 for tall
  boxes) — the add tool shares this weakness. Horizontal only Paddle ~24% vs VLM 42%,
  losing most on stacked tolerances. With tight framing Paddle still does not beat the
  VLM. `score --second-read-check [--second-read-variant]` remains to price any reader.
  **Scan-tool fix kept (2026-12-05, `69b39cf`):** a tall rectangle reads ±90 before
  upright; on the A2 tight read, vertical 36 → 96 of 294, horizontal bit-identical.
  **Arm B (Paddle PAGE detection as tray proposals) is GO-WITH-FILTER, not closed**
  (`2026-12-05-paddle-proposals-result.md`, train only): Paddle covers 87 of 204 isolated
  train misses (42.6%; tesseract 25.0% — train is not September's dev 10%), but 35.3
  far-from-gold proposals per drawing (cap 20). **Its registered gold-free filter
  (B-filter, 2026-12-06, `2026-12-06-proposal-filter-result.md`) is NO-GO:** no subset
  of `parses`/`confident`/`callout_height`/`in_view`/`not_boxed` reaches ≤ 20 far per
  doc with ≥ 20% coverage (closest 20.04 at 29.4%; all five 18.5 at 17.6%). Every rule
  removes covered and far proposals in proportion: the far ones ARE dimension text the
  client did not balloon, the verifier's finding again. **Do not propose another
  gold-free proposal filter.** Only a ballooning-policy classifier trained on train
  gold, or the client's stated policy, could reopen tray proposals.
* **A ballooning-policy classifier learned from train gold (arm C)** (2026-12-06,
  `docs/plans/2026-12-06-balloon-policy-model-result.md`). 27 row and page-context
  features, logistic regression, document-grouped out-of-fold: AUC 0.728, but **no
  threshold isolates ≥ 2 false balloons per correct value → NO-GO at selection**, dev and
  test never applied. Read quality (`has_tol`, text length) carries the ranking, which
  the shipped policy already uses; the registered mechanism (a repeated value ballooned
  once, `same_nominal`) has coefficient −0.04. With the verifier and B-filter, the third
  closure on one finding: **which printed dimensions the client balloons is not
  recoverable from the drawing or our read.** Next is the client's stated rules (B1
  shows that route works), not another model. `score --balloon-model-fit` stays.
* **B3a: dropping OVERLAPPING same-value boxes** (`overlap_duplicate`, 2026-12-07,
  `docs/plans/2026-12-07-b3a-overlap-duplicate-result.md`). Rejected at train: of 10
  firings 5 were matched rows whose survivor did NOT re-pair (missed +5), i.e. two real
  same-value callouts under boxes sharing half the smaller one. Overlap is no safer than
  `repeated_value_nearby`'s distance, only rarer. After stages 1–3 it fires 4–10 times
  per split, all on flagged rows. **Price any duplicate rule with `missed` AFTER
  re-scoring** (class_check's B3 keep rule, `passes_b3`), never with "the twin
  re-pairs" assumed. Open and larger: stage 2's `tight_cluster` trays BOTH members of
  an unflagged close pair. `class_check` prices round-2 rules on a pinned B3 base
  (`B3_BASE_*`); B1 and B3 candidates cannot share a run.
  **B3b (rows inside ruled tables → tray, `tables.table_drop`, 2026-12-07,
  `docs/plans/2026-12-07-b3b-table-drop-result.md`) PASSES; SHIPPED 2026-12-13 as stage 4
  with stored regions (§2), the history below is why that storage exists:** fires
  5 / 0 / 6 (all flagged; false −5 / 0 / −5, missed 0 / 0 / +1, precision unchanged).
  Tables are on nearly every drawing (the title block counts) but almost empty of
  balloons after masking and stages 2–3. Shipping needs table regions STORED in
  `ExtractionResult`, or `--reapply-policy` silently omits stage 4 on stored dumps,
  the plain-rect filter's trap. Digests written before 2026-12-07's fix read
  `passes: false` for a split with zero firings (B3b dev); `passes_b3` now returns
  `"not_exercised"` there, as the registration says.
* **Deploying `read-lora-v1` by ANY route** (NF4, vLLM, merge-and-requantise)
  (2026-10-05, `docs/plans/2026-10-05-read-adapter-repricing-result.md`).
  Under the shipped policy the adapter itself costs +3.33 / +4.27 before any
  serving overhead, on two independent stacks. **Do not run `mergedcontrol` /
  `loramerged`.** A re-trained adapter is NOT closed: fix `render_target` so a
  target never renders a tolerance the drawing does not print, then price it
  under the active rules with `escaped_error` as the damage counter.
* **Filling the ISO 2768 general tolerance from the title block**
  (2026-10-05, `docs/plans/2026-10-05-general-tolerance-result.md`).
  Registered CPU gate on train: **would_fix 12, would_break 63** (break rate
  0.84, Wilson upper 0.91). It fails with the worst document removed too.
  Re-scored +4.90/doc, 0/6, precision 0.755 → 0.653. Killed; nothing shipped.
  **The premise was wrong:** of 93 matched rows read without a tolerance, gold
  holds the ISO-m value on only 17. 45 carry a different *printed* tolerance
  (not a format artefact: 0 hold the table magnitude in another shape), and 16
  carry none. The handoff's "~120 train rows wrong only for the general
  tolerance" is refuted. Kept as measurement only (`app/eval/general_tolerance.py`,
  `score --gentol-check`); a test forbids any pipeline import of it. Dev and
  test were never scored with it and remain unseen.
* **A yes/no VLM verifier for phantoms** ("is the outlined region a callout an
  inspector would balloon?", 3x context crop; 2026-10-07,
  `docs/plans/2026-10-07-verifier-result.md`). Registered; closed at train
  selection. No threshold passes (each drops 1-3 correct values and no wrong
  ones, so matched precision falls), and the reason is structural: **191 of 196
  delivered train values, including 14 of 16 phantoms, get P(yes) ≥ 0.9.** The
  surviving phantoms look like real callouts because they most likely are:
  real dimensions the client chose not to balloon. Dev and test were never
  priced. Next routes are a client conversation about their ballooning policy,
  or a classifier of that policy learned on train gold; no further gold-free
  question about the drawing.
* **`predict --detect-only` as a way to cheapen the crop pass.** Detection is
  ~2/3 of per-document cost, not the reads: detection-only measured 10 m 55 s and
  23 m 45 s on dev documents 2 and 3 against a full-predict median of ~16 min, and
  document 3's detection alone exceeded that median. Kept as a diagnostic because
  it produced the measurement. **The corollary is useful though:** cutting
  detection cost — fewer or cheaper tiles, a lower `max_new_tokens`, since the
  returned JSON arrays are short — would shorten *every* run, whereas the read
  stage has little left to give.

## 4. Conventions — match these, they are load-bearing

* **TDD, strictly.** Failing test → watch it fail → minimal implementation →
  watch it pass → commit. One task, one commit. The tests here document *why* a
  behaviour exists, not just that it does; write the docstring accordingly.
* **Every aggregate must reconcile against a count that already exists.** The
  digest's identities (taxonomy sums to `n_gold`, `pred_kinds` to `n_pred`,
  per-kind `matched + false == pred`, `missed_diagnosis` to `missed`) are the
  acceptance bar. An aggregate that cannot be cross-checked is a number asking to
  be trusted.
* **A new field's default must not lie about historical data.** `Optional[...] =
  None` plus a `*_not_measured` count, never a plausible-looking `0.0`. A stale
  report once reported "all 20 frames agree" for a run where 14 disagreed, and it
  cost a full analysis cycle. See `DocScore.frame_origin_frac`.
* **Re-score, don't just re-summarise.** `runner summary` on an old report shows
  defaults for fields that report never had. If a view looks empty or perfect,
  suspect staleness first.
* **`MatchParams` is the comparability guard.** Anything that changes what a match
  *means* belongs in it, so `compare_runs` refuses a cross-mode comparison instead
  of crediting the difference as an improvement. Default to current behaviour.
* **Never judge a change on review cost alone.** An arm must also hold field
  accuracy on matched rows and not raise `escaped_rate`. `app/eval/experiment.py`
  encodes this; `weights.miss=10 > weights.escaped=5` makes cost gameable.
  **And a policy change must not buy cost by flagging more:** auto-accept
  precision must not fall and the auto-accept rate must hold (§2).
* **A behaviour change is kept only if it passes on data it was not selected
  on**: select on train (`r3-trainpredict`), validate on dev, confirm on test,
  under every guard and 6/6 weightings; register predictions BEFORE pricing;
  a rule added after its price was seen is not eligible on that split.
* **Register the MECHANISM a gate assumes, not only its threshold — and pick a
  damage counter the treatment can actually move.** Two of the last three arms
  had a registered gate whose premise was the flawed part, and in both cases the
  arm's own data had to overrule the rule that was supposed to decide it:
  - the hybrid's `field_acc >= 0.40` gate assumed read quality follows the
    READER. It tripped, and the arm was valid anyway — greedy determinism proved
    the reads had run on the 72B.
  - the crop dose's rule said "`field_acc` up AND `misplaced_matches` <= 46 ->
    take 48". Both held; 48 is the worse setting. `misplaced_matches` never
    moved (42 at both doses) while the damage landed in the flagged/silent
    split, which the rule never looked at.

  **The check is cheap: did the counter respond to the PREVIOUS dose?**
  `misplaced_matches` was already flat at 44 -> 42 before that rule was written.
  A counter that has never moved cannot falsify anything.
* **Comment the *why*, not the what.** This codebase explains the trade a line
  makes and what breaks without it. Match that density.
* Commits: imperative subject, body explaining *why*, trailer
  `Co-Authored-By: <the Claude model that wrote the commit> <noreply@anthropic.com>`.

## 5. Traps that are structural, not mistakes

* **Container `git_sha` is always `"unknown"`** (`.git` is dockerignored). Resume
  compares the whole `RunConfig`, so before detection knobs were recorded in
  `RunConfig.extra` a re-run silently skipped all 20 documents as "already
  predicted". Always use a fresh run name per experiment arm.
* **The GPU container mints and destroys its own doc-id salt**, so ids in a
  `predict` log join to nothing. Per-document facts come from `runner summary`
  under the local salt. `predict` warns about this; the warning is correct.
* **Check which GPU is free before running** — occupancy varies between the two
  H100s, and a 72B AWQ load into an occupied card falls back to Tesseract, which
  then fails every document. MIG is not currently configured despite what the
  stale CDI spec lists.
* **Scoring is deterministic here** (greedy VLM decoding): 16 unchanged documents
  gave per-document deltas of exactly `0.0` across a GPU device change. So one arm
  per hypothesis is enough, no repeats, and any non-zero delta is causal.
* **The digest-key trap.** The pre-commit hook blocks any staged `.json` whose
  content carries `"upper_tol"` or `"lower_tol"` as a quoted token — it cannot tell
  a COUNT keyed by a field name from a VALUE stored under one. Aggregate keys are
  therefore namespaced (`field:lower_tol`, `fields:char_type+nominal`). Do **not**
  reach for `SINDRI_ALLOW_DATA_COMMIT`: every future digest commit would then need
  it, which trades a permanent hole in a data guard for six characters.
* **The Bash guard denies more shapes than it first appears.** `cmd | head`,
  `a && b`, `> file`, a bare `.pdf` anywhere in the command string, and even
  `git add <file-whose-CONTENTS-mention-the-protected-root>` are all refused. Run
  sanctioned commands bare, and split a file edit from its `git add` into separate
  calls. `sync_client_data.sh` is **not** in the allowlist regex, so pulls are the
  operator's to run, not an agent's.
* **Never `git checkout` on the GPU host while a queue is running.** Bash reads
  a script incrementally, so replacing `run_gpu_queue.sh` on disk mid-run can
  corrupt the executing queue — and a checkout is exactly how code reaches that
  host. If something must be deployed while a queue runs, `scp` it to a path
  **outside** `~/sindri` (that is why `run_train_lora.sh` takes no `$REPO` and
  can run from `~`). Note also that the host **cannot fetch from GitHub** at
  all: its remote is credential-less HTTPS and its ssh key is a deploy key for
  a different repo, so code arrives by push. **The obvious recipe works exactly
  once and then blocks itself**: push to `from-operator`, check it out, and the
  next push is refused with `refusing to update checked out branch` — git will
  not update the branch a non-bare repo has checked out. The fix is to keep the
  host's HEAD **detached**, so no branch is ever current:

      # operator
      git push ssh://<host>/home/rebe_test3/sindri <branch>:refs/heads/from-operator
      # host — still detached afterwards, so the next push works too
      ssh <host> 'cd ~/sindri && git checkout --detach from-operator'

  If the host is already sitting on a branch, `git checkout --detach` once
  first. Do NOT set `receive.denyCurrentBranch=updateInstead`: that makes a
  bare `git push` rewrite the host's working tree, and a push is a far lighter
  gesture than an ssh checkout — which is the opposite of what the
  queue-corruption rule above needs. Deploying must stay a deliberate two-step
  act with a place to check that no queue is running.
* **A partial run used to score silently, and the warning that should have
  caught it could not.** On 2026-09-14 two runs were pulled and scored while
  still predicting — 5 of 15 documents and 7 of 19 — and printed headline numbers
  that read like results (118.80 against a 133.93 control; it was an artefact of
  which documents had finished). `score` now REFUSES when split members have no
  dump, because the split is the contract for which documents a run covers.
  `--allow-partial` overrides deliberately and records `missing_dumps` in the
  report, so a partial number is never quotable later without its caveat.
  The lesson generalises: `WARNING: gold docs without dumps` fires on EVERY
  healthy dev score, naming the ~80 documents in other splits, so it could never
  carry this signal. **A warning that fires identically on every healthy run is
  not a warning.**
* **Gold covers one more document than `corpus/originals` contains** (100 vs
  99, surfaced 2026-09-15 by the test split: 20 gold members, 19 drawings). A
  gold document with no drawing can never be predicted — `predict` selects on
  the drawings it can find, so it simply stops short and reports no failure.
  `score` now EXCLUDES those and prints them, like multi-sheet and oversized,
  because charging their gold rows as missed at `w=10` would measure a
  data-delivery gap rather than the model. It needs `--pdfs` to tell that apart
  from an unfinished run; without it the two are indistinguishable and the
  message says so. **The first version of the partial-run guard asserted the
  timing cause and told the operator to wait for a run that had finished hours
  earlier** — a guard that misdiagnoses costs what the warning it replaced cost.
* **A NaN confidence makes a dump WRITE-ONLY, and dodges flagging on the way.**
  pydantic accepts NaN at construction, `model_dump_json` serialises it as
  `null`, and reloading that null raises — so `r3-awqtest` cost nine GPU hours
  and could not be scored at all. float16 AWQ can produce a degenerate logits
  row whose softmax is NaN; dev never produced one in ten-plus arms and the TEST
  split did on its first outing. Worse than the crash: `review.LOW_CONF` is a
  `<` comparison and every comparison against NaN is False, so such a row is
  never flagged and ships as a silent error. Guarded now at both ends
  (`models.Confidence`, `_mean_token_confidence`,
  `mean_confidence_from_logprobs`) — **if you add a float that comes from a
  model, guard it the same way**; `float` in a pydantic model is not a promise
  that it round-trips.
* **The GPU host is unreliable, not merely slow.** 24+ users, load 80–200. In one
  evening it dropped an ssh channel mid-run, killed a container two documents from
  the end, and left the network for ~14 h *without rebooting*. Long runs belong in
  `tmux` **on the host** (`KillUserProcesses=false` is confirmed; another user's
  server has 123 days' uptime) — see `run_gpu_queue.sh`, which is resumable via
  `.complete` markers and never scores, because gold is not there.

## 6. Verify before claiming anything works

```bash
python -m pytest -q                          # 4173 passed, 2 skipped (2026-12-13; flags below)
bash ~/.claude/hooks/test-sindri-guard.sh    # guard: 51 passed, 0 failed
python3 -m app.eval.experiment               # arm decision table
```

Behind an HTTP proxy, set `NO_PROXY=127.0.0.1,localhost` AND `no_proxy=127.0.0.1,localhost`
(the shell sets the lowercase one EMPTY and Python prefers it), or the 36 local-server tests
(`review-serve`, `campaign-deck`) fail as 502. The run used for the 4173:
`env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost .venv/bin/python -m pytest -q
-p no:cacheprovider --ignore=tests/browser --ignore=tests/test_vlm_verify_region.py --deselect
tests/test_campaign_ops_smoke.py::test_local_up_serves_the_campaign_and_local_pull_packs_the_review`. `tests/test_campaign_ops_smoke.py` runs
`campaign_ops.sh`, which uses the system `python3`, so that interpreter needs PyMuPDF.
`tests/test_vlm_verify_region.py` needs `torch` to collect.

`experiment.py` now judges each arm against **the control its comparison file
names** (`run_a`), and prints it as `[vs <run>]`. The old single global control
was AWQ-and-0.6-era and reported `lora72bnf4` at +13.35 when the matched answer
is +10.00. An arm whose named control has no digest here is reported and NOT
judged, rather than silently falling back.
