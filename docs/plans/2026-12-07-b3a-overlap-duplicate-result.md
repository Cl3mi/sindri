# B3a (overlapping duplicate balloons) — result (2026-12-07): REJECTED at selection

Registration: `2026-12-06-b3-overlap-duplicate-registration.md` (`12dd841`, amendments
`6a0e2a3` and Amendment 2 in `a68278e`, all before measurement). Priced by
`score --class-check --class-rules overlap_duplicate` against the pinned B3 base
(today's policy incl. B1 stage 3), operator script `feedback/b3/b3a.sh`. Digests:
`docs/eval/b3a-{train,dev,test}.json`. DERIVED.

## 1. Against the keep rule

| | train (49) | dev (15) | test (11) |
|---|---|---|---|
| fired | 10 (all flagged) | 4 (all flagged) | 4 (all flagged) |
| 1. delivered precision | 0.8866 → 0.8866 ✔ | 0.5316 → 0.5443 ✔ | 0.9583 → 0.9583 ✔ |
| 2. matched precision | 0.9663 → 0.9663 ✔ | 0.875 → 0.8776 ✔ | 0.9583 → 0.9583 ✔ |
| 3. `escaped_error` | 6 → 6 ✔ | 6 → 6 ✔ | 1 → 1 ✔ |
| 4. false detections fall | 449 → 444 ✔ | 258 → 255 ✔ | 110 → 106 ✔ |
| 5. `missed` ≤ +1 | **433 → 438 (+5) ✘** | 104 → 105 ✔ | 127 → 127 ✔ |
| passes | **no** | yes | yes |

**Train fails clause 5, so the rule is not selected; dev and test cannot rescue it.**

## 2. Why: the "twins" were often two callouts

Of train's 10 firings:
* 5 were false detections (the expected second box);
* 5 were MATCHED rows (3 fully correct, 2 otherwise), and the surviving box did not
  take over their gold row. `missed` rose by exactly those 5.

So the survivor was already paired with a DIFFERENT gold row that has the same value.
Two real callouts with one value can sit under boxes that share half the smaller box.
Examples are stacked or adjacent repeats, and a merged box spanning both. Overlap by
half is no more specific than September's distance rule was, only rarer.
`repeated_value_nearby`'s failure mode survives in a narrower form.

The registered expectation was "`missed` changes by 0" and 5–25 firings, revised to
0–10 in Amendment 2. The firing count held; the re-pairing premise did not.

## 3. What it leaves

* **U is small now.** After stages 1–3 the rule fires 4–10 times per split, always on
  flagged rows. Those are balloons the reviewer is already asked to check, and the
  review loop's Delete removes them in one key.
* **Amendment 2's side question stays open and is the bigger one.** Stage 2's
  `tight_cluster` sends BOTH members of an unflagged close pair to the tray, the real
  one included. Deciding which twin is real before stage 2 would return a balloon
  rather than remove a false one. That needs its own registration, with clause 5's
  re-pairing check from the start.
* `overlap_duplicate` stays in `DROP_RULES` / `B3_DROPS` as a priced candidate, NOT
  active. `class_check`'s B3 base is how B3b (ruled tables) will be priced.
