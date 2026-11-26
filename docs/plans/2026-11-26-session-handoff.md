# Session handoff — 2026-11-26: client feedback round, reader merged

## What happened

The client reviewed four exported drawing/Excel pairs (share-pack export) and
returned (a) their Excel files with edited rows filled and remarks in column G,
(b) the ballooned PDFs marked up in red, (c) a mail with an overall verdict.
The operator shared the Excel files with the agent (git-ignored `feedback/`,
see `docs/eval/DATA-HANDLING.md`, "Client feedback"); the PDFs stay operator-only.

Counts-only probes showed the PDF markup is fully structured (red text spans for
remarks; red Line/Square/Circle/Ink annotations; our balloons as blue spans), so
a deterministic reader was built instead of a VLM pipeline:

* spec `docs/superpowers/specs/2026-11-26-client-feedback-reader-design.md`
* plan `docs/superpowers/plans/2026-11-26-client-feedback-reader.md`
* code `app/feedback/` + operator CLI `read_feedback.py`, tests `tests/feedback/`
  (118). Merged to `main`, not pushed.

Suite at merge: 3108 passed, 5 skipped, 1 env failure
(`test_campaign_ops_smoke`, system python3 lacks PyMuPDF), with
`tests/test_vlm_verify_region.py` ignored (no torch) and `no_proxy` set.

## Status (end of 2026-11-26)

Items 1-5 are DONE: guard 51/0, PDFs moved, originals found, reader run
twice, six rule fixes merged (`fix/feedback-reader-rules`), stage-B gate not
triggered (EXPERIMENTS.md, 2026-11-26). The four tables are in
`feedback/out/`. Still open: item 6 (push), item 7 (the brainstorm), and the
operator's on-screen spot-checks — (1) 21-0065 cross near Pos 32 does not
touch Pos 29, (2) 22-1463 cross near Pos 39 does not touch Pos 36, (3) the
large X on 22-1463 covers the material table, Pos 1-7, (4) on 21-0065, is the
"material, coating, weight" remark meant for both long frames and the small
one beside them (today a recorded tie). A disagreement becomes a failing
synthetic test first.

Run command used (the default root is the first line of the protected-roots
file, which is not the client root on this machine):

    .venv/bin/python read_feedback.py --pdfs <client-root>/feedback/pdf --originals <client-root>/corpus/originals

## Open items, in order

Each operator step runs in YOUR terminal (or with `!` in a Claude session);
the agent guard blocks every one of them for an agent, by design.

### 1. DONE 2026-11-26: guard self-test 51 passed, 0 failed

Run it in a plain terminal, NOT via `!` in a Claude session: the session
sandbox mounts `~/.claude` read-only, so the script cannot install its test
roots and reports 33 passed / 18 failed (every failure a DENY case that
needs those roots). That is the test setup failing, not the guard.

### 2. Operator: move the feedback PDFs into the protected root (plan Task 0)

    ROOT=<your client-data root>        # the first line of ~/.claude/sindri-protected-paths
    mkdir -p "$ROOT/feedback"
    mv feedback/pdf "$ROOT/feedback/pdf"

The workbooks stay in the repo's git-ignored `feedback/`.

### 3. Operator: check the originals are findable

`read_feedback.py` drops red text that is part of the original drawing by
comparing against `<root>/corpus/originals/<part>` + PDF extension, where
`<part>` is the feedback file name minus `_ballooned_feedback`. If the originals
are named differently, pass `--originals <dir>` pointing at a folder whose files
follow that naming. Without an original the part is flagged
`red_text_unverified` and the run exits 1 — the table is still written, but
red drawing notes may then appear as "remarks".

### 4. Operator: run the reader (plan Task 14, step 1)

    .venv/bin/python read_feedback.py

Paste the printed lines back to the agent (counts and part names only). Exit 0
= all checks clean; 1 = a check failed or a part was skipped/unverified (files
still written); 2 = refused (agent session, unsafe `--out`, no root known).

### 5. Agent: validate (plan Task 14, steps 2-6)

* Read `feedback/out/<part>.table.md` (never the PDFs). Report per part: check
  problems, unresolved count, region/unanchored counts, added-row and
  duplicate-row sections.
* Cross-check: every sheet row whose column G refers the reader to a note on the
  drawing must show a PDF remark in its row; one that does not is a rule bug.
* Watch list from the reviews (decide with real data, not before): a cross
  whose bbox sweeps several balloons (own section); single-stroke ink treated
  as a frame; an arrow head near a balloon that sits inside a frame; a cross
  over the callout only (`ignore_region`); tall stacks of remark lines merged
  into one remark (look at `n_spans` per remark in `marks.json`).
* Operator spot-checks ~10 links on screen; each wrong link becomes a failing
  synthetic test in `tests/feedback/test_link.py` (coordinates from
  `marks.json`, no client text), then a rule or constant fix.
* Stage-B gate: build the HPC VLM tie-breaker only if, after fixes, any page
  has > 5 unresolved links or > 10% of remarks sit in unresolved links. Log
  the decision and counts (no client text) in `EXPERIMENTS.md`.

### 6. Operator: push when satisfied

    git push origin main

### 7. Next brainstorm: turn the feedback into product changes

Start from `feedback/BRIEF.md` (git-ignored: every finding grouped into
candidate sub-projects with part/Pos sources and code pointers) and
`feedback/client-mail-2026-11.md` (the mail, verbatim). Out of scope of the
reader; brainstorm once the tables exist. Categories from
the Excel remarks and the mail (no client values here):

* **Value-column conventions the client stated**: a single printed tolerance
  implies the other is 0 (our export appears to put a lone negative tolerance
  into the UPPER column — likely a parser/export bug, check first); MIN
  dimensions; the general tolerance applies to untoleranced dimensions (this
  contradicts the premise the 2026-10-05 general-tolerance fill was killed on —
  re-read that result before acting); edge breaks (nominal 0); flatness
  (nominal 0, upper = value); a separate "Angle" characteristic type.
* **Never balloon**: drawing revision-index markers, section-view labels, count
  multipliers ("4x" belongs to the dimension beside it), bracketed reference
  dimensions.
* **Anchor placement**: point at the dimension, not at its multiplier.
* **Numbering order**: clockwise per view, then the next view — today
  `app/pipeline/place.py` numbers in banded raster order, which the client
  calls confusing, especially with detail views off the main grid.
* **Balloon style**: slightly thicker circle and leader, ideally a setting
  (`app/pipeline/ballooned_pdf.py` hardcodes radius 9 pt, stroke 1.5); size must
  stay proportional on other sheet formats.
* **Detection**: the same dimension found in one place and missed in another;
  whole regions missed; a few values that appear nowhere on the drawing.
