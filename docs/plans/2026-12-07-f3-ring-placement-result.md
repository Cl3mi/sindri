# F3 — bubbles on a ring around each part: result (2026-12-07)

Registration: `2026-12-07-f3-ring-placement-design.md` (§5 keep rule, binding). Plan:
`2026-12-07-f3-ring-placement-plan.md`. Measured by the operator: `feedback/f15/measure.sh`
(`numbering_check.py` placing the SAME v4 numbering by nearest and by ring, on dev `r6-d1`
(20 docs), test `r5-controltest` (19) and the 4 feedback drawings), with renders by
`feedback/f15/render.sh`. Counts-only output: `feedback/out/numbering-check-f15.json`
(git-ignored).

**Verdict: KEPT BY OPERATOR OVERRIDE.** Registered term 1 (leader crossings) fails on
every split. The operator compared the ring and nearest renders and kept ring
(2026-12-07), as with F1.3b and `limit_filled`.

## 1. The keep rule, term by term

| term | dev | test | feedback | result |
|---|---|---|---|---|
| 1. `leader_crossings` ring < nearest | 5 → **13** | 29 → **47** | 1 → **8**; 3 of 4 drawings worse | **fail** |
| 2. bubble `hard_steps` ring < nearest | 159 → 152 | 122 → 111 | 46 → 44 | pass |
| 3. `bubbles_on_ink` ring ≤ nearest | 3 → 3 | 4 → 2 | 2 → 1 | pass |
| 4. `leader_mean_mm` ring ≤ 2.0 × nearest | 14.1 → 24.4 (1.73×) | 14.7 → 21.4 (1.45×) | 14.6 → 24.8 | pass |
| 5. operator's visual check | | | | passed: ring kept by override |

Bubble rank mean, nearest → ring: dev 4.54 → 4.43, test 4.58 → 4.29, feedback
5.78 → 5.55.

Diagnostic, not a keep term: `leaders_on_ink` 139 → 204 (dev), 128 → 180 (test),
49 → 74 (feedback).

## 2. What it did (counts only)

* **The ring reads in order but crosses more.** Bubble `hard_steps` fell on every split,
  which is the "9, 10, 12, 11" fault the client named. Crossings rose instead of falling.
* **Fallbacks are far above expectation.** 97 of 518 outer-band balloons on dev (19%)
  and 120 of 359 on test (33%) fell back to the nearest search, against the < 15%
  expected (§6). Test's `ef4c0de1` placed 5 on the ring against 19 fallbacks, and
  `9a66aa77` 6 against 8.
* **Mechanism, read from the counts and not verified on the drawings.**
  * The outline is the part's DILATED ink envelope (F1.3b), so it already encloses the
    part's own dimension lines and text. A ring outside it puts every outer leader
    across those dimensions, hence `leaders_on_ink` +45%.
  * The long ring leaders then cross the short ones of fallback and inner-band balloons,
    hence the crossings.
  * The new crossings concentrate on dev `1a007bc4` (2 → 8), test `9a66aa77` (1 → 8)
    and `69872454` (0 → 6 on test, 1 → 6 on feedback).
* **A few very long leaders.** Dev `7bd2fd06` and `01806166` average about 55 mm,
  against 14 mm under nearest. Term 4 holds in aggregate.
* **Render note.** `69872454` is exported from two runs (75 and 63 rows). F1.3b's
  name-collision fix kept both pairs, 12 pairs per folder.

## 3. What ships

* `ring-v1` (`app/pipeline/ring.py`, the ring pass in `place.place_balloons`) at
  extraction, `export_share.refresh_result` (default `placement="ring"`), exports and
  campaign builds.
* `export_share.py --placement nearest` gives the pre-F3 placement.
* `PLACEMENT` is recorded in `RunConfig.extra`, the review header and `campaign.json`.
* Inner-band, title-block, unoutlined and tray balloons keep the nearest placement.

## 4. If placement is revisited

The counts point at the ring's position, not at its ordering. Candidate registrations,
each its own arm:
* a ring BETWEEN the part's ink and its dimension chains: an outline traced from the
  undilated ink;
* a ring only where nearest placement swaps neighbours.

Watch `leaders_on_ink`, `ring_fallback` and the drawings named above. Not a re-tune of
`RING_GAP_PT`, the spacing or the reach: the registration fixed them.
