# Round 2 close: session handoff (2026-12-07)

Supersedes `2026-12-07-session-handoff.md`, which planned this session (F1.3a → F1.3b → F3).
Everything in it is now done or decided.

## 1. What this session did

| item | outcome | doc |
|---|---|---|
| F1.3a: parts by ink, balloons by membership (`views-spiral-v3`) | **NOT KEPT** (hard_steps up on dev and test); v2 shipped again, code kept dormant | `2026-12-07-f1.3a-parts-result.md` |
| F1.3b: order along the outline, spiral inward (`views-spiral-v4`) | **SHIPPED by operator override** (test terms failed; `closes_on_start` 8 → 1 overall) | `2026-12-07-f1.3b-outline-spiral-result.md`, ADR 0013 |
| F3: bubbles on a ring per part (`ring-v1`) | **SHIPPED by operator override** (leader crossings rose; bubble order improved) | `2026-12-07-f3-ring-placement-result.md`, ADR 0014 |
| `feedback_class_check` matched the client's crossed balloons by number under the shipped numbering | **FIXED** (`rule="banded"`), confirmed by the operator: 4 of 4 parts measured | `feedback/out/class-check-recheck.json` |
| Round-2 re-balloon of the operator's 11 drawings (`reballoon-2026-12`) | rendered now (v4 + ring) and before (v2 + nearest) for the operator | `feedback/round2/close.sh` |

Also from the reviews:
* the review UI numbers confirmed rows only, with suggestions after them;
* a drop on a suggestion row lands after the last balloon;
* a moved anchor forgets its stored part;
* export file names no longer collide when one drawing sits in two runs.

The full suite stood at 4018 passed on the merged F3 branch.

## 2. Open

* **Operator, outward-facing:**
  * export and send the round-2 share pack (the 4 feedback drawings);
  * send `feedback/client-questions-2026-12.md`;
  * push `main`.
* **Owed runs:**
  * a native test predict run of the shipped D1 config;
  * grading the rehearsal campaign.
* **Parked:**
  * B3b (needs stored table regions);
  * a pre-stage-2 dedupe;
  * the follow-ups named in the F1.3b and F3 result docs (an undilated outline, a ring
    between ink and dimension chains).
* Everything is listed in `ROADMAP.md`.

## 3. Traps learned this session

* The shell sets `no_proxy` EMPTY, and Python prefers the lowercase name, so the local-server
  tests need BOTH: `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost ...`.
* Two subagents committing at once share one git index. Give each explicit commit paths
  (`git commit -- <files>`); for new files, `git add` the paths first.
* A per-row derived field (F1.3a's `view`) goes stale when the row moves. Store geometry
  per view.
* Identity and pos-reversed re-scores are Δ 0.0 on dev/test: `pos` never reaches scoring,
  so numbering and placement are judged by `numbering_check` and the operator.
