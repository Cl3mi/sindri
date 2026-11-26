# Client feedback reader — design

Date: 2026-11-26. Status: implemented; updated to the decisions accepted in code review.

## Why

The client reviewed four of our exported drawing/Excel pairs (the share-pack
export: our confirmed rows rendered as blue balloons on the clean drawing, plus
our Excel). They returned:

* the **Excel** files, edited rows filled yellow and a free-text remark in
  column G (shared with the agent by the operator; see "Data handling");
* the **ballooned PDFs**, marked up in red: crosses over balloons that should
  not exist, rectangles and circles around regions, arrows and plain lines to
  typed remarks, questions and statements;
* a **mail** with the overall verdict (Excel format and balloon size fine;
  inconsistent detection, whole regions missed, raster-order numbering instead
  of clockwise-per-view, a few invented values; thicker / configurable balloon
  stroke wanted).

The Excel remarks are readable as-is. The PDF markup is not, and it is where
the region-level feedback (missed areas, discarded balloons, questions) lives.
This tool turns that markup into a per-balloon table an agent can debug from.
Turning the feedback into product changes is a **separate, later brainstorm**.

## What the markup actually is (measured, counts-only probes)

Two probes over the four PDFs (no client text printed) established that the
markup layer is fully structured, so no OCR, handwriting reading or VLM is
needed to *extract* it:

| Client mark | PDF form | Recoverable exactly |
|---|---|---|
| Typed remarks (4-28 per page) | red Arial text spans in the page content | text + bbox |
| Our balloon numbers | blue text spans (our export) | number + position |
| Arrows | `Line` annotations, arrowhead at the end (`line_ends` 0-4) | tail, head |
| Plain lines | `Line` annotations, no heads (0-0) | endpoints |
| Regions | `Square` / `Circle` annotations | rect |
| Freehand | `Ink` annotations, 1-2 strokes | stroke points |

Every annotation is red. The blue-span count equals the Excel row count on all
four files, a free reconciliation for balloon recovery. Red content paths
(frames around the typed remarks) also exist; they are not needed.

Our export (`app/pipeline/ballooned_pdf.py`) draws each balloon as a blue
number inside a blue circle of radius 9 pt, with a blue leader from the rim to
2.5 pt outside the callout box. The extractor reads that format.

The one hard problem left is **association**: which remark belongs to which
mark or balloon when there is no connecting line or remarks sit close together.

## Approach

**A (this spec): deterministic geometry on CPU.** Rules link remarks, marks and
balloons; every link records how it was made, and anything ambiguous is listed
as unresolved rather than guessed.

**B (optional second stage, gated below): local VLM tie-breaker on the HPC host**
for unresolved links only. One crop per unresolved mark, the mark highlighted,
candidate remarks labelled A/B/C; the model answers one letter. Stored as
`method: vlm`. Drawings already travel to that host for `predict`, so B opens no
new data path. B only consumes A's `unresolved` list; nothing else changes.

**Rejected: VLM-first** (describe the page's markup). It discards exact text and
coordinates we already have, can invent remarks, and is not checkable.

## Components

New package `app/feedback/` (analysis tooling: not product, not the scoring
harness). It does not import `app.pipeline`; only its tests do. It is run by the
operator through a repo-root `read_feedback.py`, like `export_share.py`. It is
**not** a `runner` subcommand, because that would mean widening the agent guard.

| Module | Responsibility |
|---|---|
| `extract.py` | one page → `Comment` (merged red spans: text, bbox), `Balloon` (blue number, centre, leader end), `Mark` (`arrow` / `line` / `rect` / `circle` / `ink`, geometry). PyMuPDF only, no rules. |
| `crosses.py` | marks → `Cross`: two plain lines intersecting near their midpoints, or a 2-stroke ink. A stroke ending on a remark makes a leader, never an X; the two strokes must be of similar length (ratio) and cross at a real angle. Separate because it is the rule most likely to need tuning. |
| `link.py` | primitives → `Link`s. Pure geometry, no I/O. |
| `sheet.py` | feedback Excel (`Inspection` sheet) → rows by `Pos.`: our values (columns B-E), client-filled flag (`yellow`, any solid fill), column G remark; a duplicate `Pos.` keeps the first row and is a problem; rows with content but no `Pos.` (characteristics the client added) are kept separately. |
| `report.py` | links + rows → `<part>.marks.json`, `<part>.table.md`, checks. |
| `read_feedback.py` | pairs each part's ballooned feedback PDF with its feedback workbook by the part stem, writes the output dir, prints counts only. A pair that cannot be read prints `ERROR <part>` with the exception type and the run continues. `--originals` filters red drawing text (below); `--out` is refused inside a protected root or at a non-git-ignored repo path. |

## Linking rules

Distances are named constants in points and are written into every output, so
two runs are comparable. Rules apply in this order; a mark is consumed once.

1. **Remark blocks**: red spans merge when they overlap horizontally and the
   vertical gap is < 1.5 x line height.
2. **Crosses**: a cross whose larger side is under `AREA_CROSS_MIN` (150 pt) is a
   balloon mark and covers only balloons whose centre is within radius +
   `CROSS_STROKE_TOL` (3 pt) of a stroke segment (measured: true hits 0.2-4.4 pt,
   over-discarded neighbours 17-22 pt). A larger cross is an area mark and
   covers every balloon whose circle meets its bbox. Covered balloons → verdict
   `discard`; none → `ignore_region`. A remark attaches only after rule 5 (see
   5b).
3. **Arrows**: the tail takes the NEAREST remark within `REMARK_REACH` (12 pt,
   point to bbox; the client's text-box frame sits 7-11 pt off the text), only if
   unique (runner-up at least 1.5x farther, else the link is **ambiguous** with
   `candidates`). The head points at the dimension, not at our balloon, so a
   balloon is a candidate when the head is within `HEAD_TO_BALLOON` (20 pt) of
   its rim OR within `HEAD_TO_CALLOUT` (30 pt) of its leader end; its score is
   the nearer of the two. A head inside a rim wins outright; otherwise the best
   score wins only if the runner-up's (over ALL balloons, no cutoff) is at least
   1.5x larger, else the link is **ambiguous** and keeps both as
   `balloon_candidates` with no `balloon_pos`. No balloon: the rect/circle/ink
   frame it lands in (chain remark → shape → balloons); else a bare point,
   `region`.
4. **Leaders** (plain lines not part of a cross): one end reaching a remark
   (same `REMARK_REACH` and uniqueness as a tail), the other a balloon (same
   head rule) or shape → same chain. A leader from a remark into empty space is
   a **region** link (`balloon_pos` empty, `region` = the far end).
5. **Rect / circle / leftover ink** is a frame, except: a rect/circle with both
   sides under `MIN_FRAME` (10 pt) is a stray click, and an ink counts only if
   one stroke is closed (start-end gap at most `INK_CLOSED_FRAC` = 0.2 of its
   bbox diagonal; measured: open strokes 0.5-0.98, the real loop 0.02). Both
   others go to `unused_marks`. A frame contains every balloon whose centre OR
   leader end lies inside, so a balloon outside the frame pointing in counts. A
   frame without a remark from rules 3-4 takes the **unique nearest** block
   within 40 pt (runner-up at least 1.5x farther). A remark claimed as nearest
   by two frames makes both **ambiguous**. Candidates of an ambiguous link are
   never anchored elsewhere.
   5b. **Crosses take a remark**: after frames and before rule 6, each cross
   without a remark takes the nearest FREE remark (not tied by an arrow or
   leader, not claimed by a frame) within 40 pt, rect to rect, unique by the
   same 1.5x rule; a tie, or one remark wanted by two crosses, is ambiguous.
   The verdict is unchanged. (Measured: one real case at 29 pt; every other
   cross had its nearest remark 53 pt or more away.)
6. **Leftover remarks**: a clear nearest balloon within **20 pt** of its rim
   whose runner-up is at least 1.5x farther → `nearest_balloon`; otherwise
   `unanchored` (a general remark).
7. **Shapes or arrow heads with no balloon** → `region_no_balloon` (a region we
   missed, or one to ignore; the remark says which, the tool does not guess).
   Every link that hits a balloon also carries a `region` (the head / far end),
   so reports orient at the point, never at the page origin.

The tool does not classify what a remark means. It stays raw text.

## Output (git-ignored, under `feedback/out/`)

`<part>.marks.json`: `thresholds`, primitives with ids and geometry, `links`
(`id, comment_id, mark_ids, balloon_pos[], method, ambiguous, candidates[]`),
`unresolved[]` (stage B's input: a SUPERSET: every `ambiguous` link plus every
link with no remark and no verdict, e.g. a rect with no remark or an arrow with
no tail remark; a cross needs no remark and is never unresolved), `checks`.

`<part>.table.md`: one row per Excel `Pos.` —
`Pos | our values B-E | yellow | Excel G | PDF verdict | PDF remark(s) | method` —
then sections `region_no_balloon`, `ignore_region`, **crosses over several
balloons** (an X that discards more than one balloon: not a problem, but worth an
eye), `unanchored remarks`, `unresolved` (ambiguous links show `balloons tied`),
and **rows the client added without a Pos** (B-E and G), each with remark text
and the nearest balloon numbers for orientation. A balloon with a remark but no
workbook row still gets a table row.

**Checks**, printed as counts: blue balloons == Excel rows and each `Pos.`
found exactly once (on the page and in the sheet); no blue number without a
balloon circle; one page; every red span in exactly one remark; every annotation
consumed or listed unused; every remark linked, unanchored or ambiguous. A
failed check is printed and exits non-zero, but the files are still written
(the C2 grader's exit-3 pattern).

## Data handling

* The **PDFs move into the protected root** (its `feedback/pdf/` directory) so
  the agent guard covers them like every other drawing; `read_feedback.py`
  reads them from there and only the operator runs it.
* The **workbooks and `feedback/out/` stay in the repo's git-ignored
  `feedback/`**, by the operator's decision of 2026-11-26: remark text and our
  own exported values may enter agent context, the same status as the Excel
  column G. No drawing pixels and no other drawing text. A test asserts that
  `.gitignore` covers `feedback/`, and a test asserts that drawing text in a
  non-red colour never reaches the output.
* **Red drawing text**: some drawings print red notes themselves. With
  `--originals` (default: the root's `corpus/originals`) every red span of the
  feedback page whose text equals a red span on the original's page 0, centres
  within 2 pt, is dropped and counted (`red_drawing_spans_dropped`). Without the
  original the checks carry `red_text_unverified` and the terminal says
  `unverified`.
* `--out` is refused with a fixed sentence inside a protected root, and inside
  the repo unless git ignores the path.
* `docs/eval/DATA-HANDLING.md` gets a section stating this exception and its
  limits.

## Testing

TDD. Every test builds its PDF on the fly with PyMuPDF (red spans, line
annotations with and without heads, square/circle/ink annotations), and draws
the balloons with the **real** `render_ballooned_pdf`, so a renderer change
(e.g. the thicker stroke the client asked for) breaks a seam test instead of
silently finding nothing. `link.py` has one test per rule plus: equidistant
remarks → `ambiguous`; a balloon outside a frame whose leader points in; a cross
over no balloon; an arrow ending in empty space. `sheet.py` is tested on a
generated workbook with yellow fills and column G.

## Validation on the real pages

1. The operator runs `read_feedback.py`; the agent reads the four tables and
   the check counts.
2. **Built-in cross-check**: every Excel row whose column G refers the reader to
   a note on the drawing must receive a linked PDF remark. One that does not
   means a rule is wrong.
3. The operator spot-checks about 10 links against the PDF; rules are fixed by
   test first.
4. **Stage B gate**: build the HPC tie-breaker only if, after rule fixes, more
   than 5 links per page or more than 10% of remarks are still `ambiguous` or
   unresolved. Otherwise the operator resolves the residue by hand.

## Out of scope

Acting on the feedback: tolerance conventions (one-sided tolerance, MIN
dimensions, general tolerance, edge breaks, flatness, angles), exclusions
(revision indices, section labels, count multipliers, bracketed reference
dimensions), anchor placement, clockwise-per-view numbering, balloon style and
scaling, detection consistency and recall. Each is brainstormed next, with
these tables as input.
