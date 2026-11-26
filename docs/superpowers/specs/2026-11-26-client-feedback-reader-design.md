# Client feedback reader — design

Date: 2026-11-26. Status: approved in brainstorming, not yet planned.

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
| `crosses.py` | marks → `Cross`: two plain lines intersecting near their midpoints, or a 2-stroke ink. Separate because it is the rule most likely to need tuning. |
| `link.py` | primitives → `Link`s. Pure geometry, no I/O. |
| `sheet.py` | feedback Excel → rows by `Pos.`: our values (columns B-E), yellow flag, column G remark. |
| `report.py` | links + rows → `<part>.marks.json`, `<part>.table.md`, checks. |
| `read_feedback.py` | pairs each part's ballooned feedback PDF with its feedback workbook by the part stem, writes the output dir, prints counts only. |

## Linking rules

Distances are named constants in points and are written into every output, so
two runs are comparable. Rules apply in this order; a mark is consumed once.

1. **Remark blocks**: red spans merge when they overlap horizontally and the
   vertical gap is < 1.5 x line height.
2. **Crosses** cover every balloon whose circle meets the cross bbox → verdict
   `discard`. A cross over no balloon → `ignore_region`. A remark attaches only
   through rules 3-5.
3. **Arrows**: the tail takes the remark block whose bbox, inflated by 6 pt,
   contains it. The head takes a balloon within 12 pt of its circle; else the
   rect/circle it lands in (chain remark → shape → balloons); else a bare point,
   `region`.
4. **Leaders** (plain lines not part of a cross): one end touching a remark
   block, the other a balloon or shape → same chain.
5. **Rect / circle** contains every balloon whose centre OR leader end lies
   inside, so a balloon outside the frame pointing in counts. A shape without a
   remark from rules 3-4 takes the **unique nearest** block within 40 pt
   (runner-up at least 1.5x farther), else it is `ambiguous` with both
   candidates kept.
6. **Leftover remarks**: exactly one balloon within 40 pt → `nearest_balloon`;
   otherwise `unanchored` (a general remark).
7. **Shapes or arrow heads with no balloon** → `region_no_balloon` (a region we
   missed, or one to ignore; the remark says which, the tool does not guess).

The tool does not classify what a remark means. It stays raw text.

## Output (git-ignored, under `feedback/out/`)

`<part>.marks.json`: `thresholds`, primitives with ids and geometry, `links`
(`id, comment_id, mark_ids, balloon_pos[], method, ambiguous, candidates[]`),
`unresolved[]` (stage B's input: every `ambiguous` link plus every rect/circle
left with no remark; a cross needs no remark and is never unresolved), `checks`.

`<part>.table.md`: one row per Excel `Pos.` —
`Pos | our values B-E | yellow | Excel G | PDF verdict | PDF remark(s) | method` —
then sections `region_no_balloon`, `unanchored`, `ambiguous`, each with remark
text and the nearest balloon numbers for orientation.

**Checks**, printed as counts: blue balloons == Excel rows and each `Pos.`
found exactly once; every red span in exactly one remark; every annotation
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
