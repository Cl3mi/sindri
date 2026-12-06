# Session handoff — 2026-12-07: client feedback round 2, numbering next (F1.3a)

Read this first in a fresh session, then `CLAUDE.md` (§1 hard rules, §4 conventions) and
the two F1.3a documents named below. Supersedes `2026-11-26-session-handoff.md` as the
newest state. Nothing here holds a client value.

## 1. What this development path is

**Sindri** auto-balloons engineering drawings for an inspection client. It:
* detects every inspection characteristic with a VLM;
* reads its value into an Excel row (the client's report macro will import it);
* draws numbered balloons on the PDF.

A reviewer checks and corrects the result in our review UI before it is delivered.

**The client's rule decides what "better" means: precision over recall.** Every value
delivered UNFLAGGED must be true. Missing a value is less bad than shipping a wrong one
or a false balloon. Arms are judged on:
1. delivered precision (correct / everything shipped unflagged, false balloons
   included), matched precision, and silent errors (`escaped_error`);
2. then false detections;
3. then recall.

Review cost (`weights.json`) is reported, not trusted.

**This path is client feedback round 2** (`docs/plans/2026-12-01-feedback-round2-plan.md`):
fix what the client marked on our first deliveries. It covers:
* detection gaps (D1, done);
* balloons that should not exist (B1/B2 done in round 1; B3 now);
* numbering the client cannot follow (F1/F1.2 done; **F1.3 now**);
* bubble placement (F3, after F1.3).

In parallel this session ran the Paddle/proposal/classifier arms (§3). They closed the
question of whether more value can be won automatically from the drawing alone.

## 2. The long-term goal

When round 2 is complete, a delivered drawing should look like the client's own
stamping:
* **No false balloons the client must delete.** Rules for every class the client
  names, the tray for doubtful rows, region removal for whole tables or second
  articles.
* **No unflagged wrong value.** The flag and drop policy (CLAUDE.md §2).
* **Balloons numbered per part, clockwise, outside-in, in reading order** (F1 → F1.2 →
  F1.3), each part kept separate even when the detector found only a few of its
  balloons.
* **Bubbles placed so their order reads in number order**, without crossing leaders
  (F3).
* **A review that is cheap:** one keystroke per decision (the review loop, shipped
  2026-12-03).

After that:
1. a second delivery to the client for feedback round 3;
2. the hosted review campaign, whose grading (C2) measures the reviewer's real effort;
3. the client's stated ballooning rules, turned into B1-style rules
   (`feedback/client-questions-2026-12.md` asks for them).

The automated-precision direction is closed: the remaining false balloons are
dimensions the client chose not to balloon, and that choice is not in the drawing
(§3, three closures).

## 3. What happened 2026-12-02 → 12-07 (all merged into `main` locally, NOT pushed)

| item | outcome | where |
|---|---|---|
| r6 / D1 detection truncation | shipped; plain-rect filter OFF; dev control `r6-d1` | CLAUDE.md §2, `2026-12-01-d1-result.md` |
| review loop UX (↓/↑, Enter, E, Delete, manual order) | shipped | CLAUDE.md §2 |
| Paddle as a second READER (arms A, A2) | rejected; VLM reads better even with tight crops | `2026-12-03-paddle-second-read-result.md` |
| scan tool reads tall rectangles sideways first | kept (vertical reads 36 → 96 of 294) | `69b39cf`, `2026-12-05-paddle-proposals-result.md` §2 |
| Paddle PAGE detection as tray proposals (arm B) | finds 42.6% of isolated misses, but 35 far proposals per drawing | same doc |
| gold-free proposal filter (B-filter) | NO-GO: far proposals are unballooned dimensions | `2026-12-06-proposal-filter-result.md` |
| ballooning-policy classifier from gold (arm C) | NO-GO at selection (AUC 0.73, no usable threshold) | `2026-12-06-balloon-policy-model-result.md` |
| client question sheet (German, 12 questions) | written, NOT SENT; operator checks the intro, then sends | `feedback/client-questions-2026-12.md` (git-ignored) |
| B3a: overlapping duplicate balloons | rejected at train (missed +5: two real callouts under overlapping boxes) | `2026-12-07-b3a-overlap-duplicate-result.md` |
| B3b: balloons inside ruled tables → tray | passes, small (≈ 5 flagged per split); PARKED, not shipped | `2026-12-07-b3b-table-drop-result.md` |
| `passes_b3` zero firings → `not_exercised` | fixed | `f1d0b2e` |
| **F1.3a design + registration + plan** | **written; no code yet** | §4 |

New pricing tools, all counts-only, hardened `--*-out` flags, operator-run:
* `score --second-read-check`;
* `--proposal-check`;
* `--balloon-model-fit` / `--balloon-model`;
* `--table-check`;
* `--class-check --class-rules overlap_duplicate` (B3 base).

Each prices a future candidate in one run.

## 4. Continue here: implement F1.3a with subagents

* Design and registration (binding, written before any run):
  `docs/plans/2026-12-07-f1.3a-parts-design.md`.
* Plan (7 TDD tasks, complete code and tests): `docs/plans/2026-12-07-f1.3a-parts-plan.md`.
* Branch: **`feature/f13a-parts`** (design and plan committed, merged into `main` with
  this handoff). Implement on it.

**What F1.3a does:** the numbering rule `views-spiral-v3`.
* **(a)** An ink island is a PART when its ink is ≥ 10% of the largest island's.
  Balloon counts no longer decide, so a real part with 1–2 detected balloons keeps its
  own order.
* **(b)** A balloon belongs to the island under its anchor (the label grid), stored per
  row as `Characteristic.view`, instead of the smallest bounding box containing it.
  An L-shaped part can no longer capture its neighbour's balloons.
* With no membership the rule is exactly v2, so one function orders both sides of the
  comparison.
* The review UI's `numbering.js` mirrors it, pinned by the seeded parity fuzzer.

**How to execute (operator's instruction):** use **superpowers:subagent-driven-development**.
* One fresh implementer subagent per task, then a spec-compliance review and a
  code-quality review between tasks.
* Brief each subagent with the plan's task text, CLAUDE.md §1 and §4, and these
  traps:
  * no heredoc or `>` redirect, and no `cmd | tail` / `&&`, in any command touching
    client paths; a heredoc whose body contains `.report.json` is denied (use the Edit
    tool);
  * throwaway scripts go in the repo's git-ignored folders, never `/tmp` or outside
    the repo;
  * strict TDD;
  * never widen the guard.
* After Task 7:
  1. run the full suite (command in the plan's header);
  2. merge into `main` locally;
  3. hand the operator `bash feedback/f13/measure.sh` (created in Task 7, modelled on
     `feedback/f12/measure.sh`).
* The operator pastes back the printed lines and looks at `~/f13-renders`. Judge by the
  design's §4 keep rule:
  1. `hard_steps` v3 < v2 on dev AND test, and on ≥ 3 of the 4 feedback drawings;
  2. long jumps ≤ 1.10 × v2;
  3. the operator's visual check;
  4. the identity re-score.
* Then write the result doc, the `EXPERIMENTS.md` entry and a CLAUDE.md §2 line, as
  every arm here does.

## 5. After F1.3a, in order

1. **F1.3b — within-part order** (design to brainstorm with the operator first):
   * layer by distance to the part's OUTLINE instead of the convex hull, for the "7, 8,
     10, 11, 9" errors near concave edges;
   * the operator's note (2026-12-03): some spirals close too TIGHTLY, so the last
     balloon of a part lands next to the first and reads as a jump back. Candidate
     metric: the distance from a view's last balloon to its first k, against the view
     size. Ask the operator what "wider" should look like before designing; it was not
     defined.
2. **F3 — order-preserving bubble placement** (round-2 plan §1, finding P):
   * place bubbles around each part in the same angular order as the numbers;
   * refuse spots that cross another leader or sit on line work;
   * `numbering_check` gains bubble-order agreement and leader-crossing counts
     (plan §3).
3. **Round-2 close:** re-balloon the operator's drawing set, the operator's visual
   check, a share pack (CLAUDE.md §1) for the client.

## 6. Open operator decisions and owed items

* **Send `feedback/client-questions-2026-12.md`** after checking its intro paragraph.
  The answers become B1-style rules, priced with `score --class-check`.
* **B3b shipping** (parked): ship only if the client's crossed material-table balloons
  matter. Shipping requires storing table regions in `ExtractionResult` (else
  `--reapply-policy` silently omits it) and one predict run.
* **A pre-stage-2 dedupe** (from B3a): `tight_cluster` sends BOTH members of an
  unflagged close pair to the tray, the real one too. A rule picking the real twin
  first would return a balloon. It needs its own registration with the after-re-score
  `missed` check.
* **Owed:** a native test predict run of the shipped D1 config (test still compares
  against `r6base-reapply-test`, DERIVED); grading the rehearsal campaign;
  `docs/plans/2026-12-03-*` review-loop items the operator raised.
* **252 commits on `main` are unpushed.** Pushing is the operator's call.

## 7. How work runs here (the short version; CLAUDE.md is the long one)

* The agent's shell CANNOT see the client data root, `~/.cache` or the network. Every
  runner command on real data is the operator's: write ONE script in a git-ignored
  folder (`feedback/<topic>/`), they run it, then read the counts-only digests it leaves
  in `feedback/<topic>/out/`. Copy digests worth keeping to `docs/eval/` (check for
  quoted `upper_tol` / `lower_tol` tokens first).
* Every arm:
  1. registration committed BEFORE any measurement; amendments only before data,
     each committed and dated;
  2. select on train, confirm dev, then test;
  3. result doc + `EXPERIMENTS.md` entry + CLAUDE.md line;
  4. branch → local merge into `main`.
* Tests:
  * full suite with `NO_PROXY=127.0.0.1,localhost`, ignoring `tests/browser` and
    `tests/test_vlm_verify_region.py`, deselecting the `campaign_ops` smoke test (all
    environment gaps);
  * 3940 passed at `f1d0b2e`;
  * browser tests run in the operator's terminal.
