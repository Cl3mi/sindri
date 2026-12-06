# Arm B-filter — result (2026-12-06): NO-GO, Paddle proposals stay a diagnostic

Registration: `2026-12-05-proposal-filter-registration.md` (`554c228`, amendments
`f157475` and `2e90f5b`, all before measurement). One Paddle run on train
(`r3-trainpredict`, scoped, `--reapply-policy`, 49 documents) priced all 31 subsets of
the five rules. Digest: `docs/eval/paddle-bfilter-train.json`. DERIVED. Dev and test
untouched.

## 1. Gates and reproduction

`scale_mismatch = page_mismatch = no_drawing = 0`, and the identity gate held. The
unfiltered counts reproduce arm B exactly: 87 of 204 isolated covered, 35.3061 far per
document. So the second Paddle pass saw the same proposals.

## 2. The selection: none eligible

Eligible means far per doc ≤ 20 AND isolated covered ≥ 41 (20% of 204). No subset is
both:

| subset (selected rows; all 31 in the digest) | isolated covered | far / doc |
|---|---|---|
| none (arm B) | 87 (42.6%) | 35.3 |
| `not_boxed` (best coverage) | 86 (42.2%) | 33.2 |
| `parses` | 83 (40.7%) | 31.3 |
| `parses + callout_height + not_boxed` | 71 (34.8%) | 22.6 |
| `parses + confident + callout_height + not_boxed` | 60 (29.4%) | **20.04** (just over the cap) |
| `confident + callout_height + in_view + not_boxed` | 50 (24.5%) | 20.1 |
| all five (the only subset under 20) | 36 (**17.6%**, under 20%) | 18.5 |

**Per the registration: NO-GO for tray rows.** The near misses (20.04, 20.1) are not
eligible, and the rule is not re-tuned after seeing them.

## 3. Why no filter works: no rule separates far proposals from covered ones

Unfiltered, there are about 20 far proposals per covered isolated miss (1730 / 87).
Every subset keeps that ratio or makes it worse:
* `parses`: 1532 / 83 ≈ 18.5
* `parses + callout_height + not_boxed`: ≈ 15.6
* all five: 906 / 36 ≈ 25

The rules remove covered and far proposals roughly in proportion. That means the far
proposals look like dimension text on every axis measured: they parse as a dimension,
read confidently, have callout height, sit inside views, and are not boxed.

The registration's fallback expectation said exactly this: far proposals are mostly
real dimension text the client chose not to balloon. It is the verifier's finding
again (`2026-10-07-verifier-result.md`), now from a second, independent direction.
Gold-free features of the drawing cannot tell a ballooned dimension from an
unballooned one.

`in_view` was the weakest rule (alone 75 covered, 31.4 far). The missed callouts sit
inside views as much as the unballooned text does.

## 4. What it leaves

* Paddle page detection DOES find text at 42.6% of isolated train misses (tesseract
  25%). But each find comes with about 20 unballooned dimensions, so as tray rows it
  would bury the reviewer.
* The open route is the one the verifier's closure named: a classifier of the CLIENT'S
  BALLOONING POLICY learned on train gold (supervised: what makes a printed dimension
  one they balloon), or a conversation with the client about that policy. A gold-free
  rule is not going to do it.
* `score --proposal-check` stays. It prices any future proposer or filter in one run.
