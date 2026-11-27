# Balloon style (feedback sub-project F2) — design

Date: 2026-11-27. Status: approved section by section in the brainstorm.
Source: client feedback round 1 (`docs/plans/2026-11-26-session-handoff.md` §7;
the git-ignored `feedback/BRIEF.md` §F, "Style"). No client values here.

## 1. Goal

The client asked for a "slightly thicker circle and leader, ideally a setting";
the size is good on the drawings they returned, but it "must stay proportional on
other formats/resolutions". Today `app/pipeline/ballooned_pdf.py` draws every
balloon at a fixed 9 pt radius, 1.5 pt circle, 1.0 pt leader and 10 pt number,
on an A4 sheet and an A0 sheet alike, and `app/pipeline/place.py` duplicates the
9 pt to keep balloons off the drawing's ink.

Out of scope: numbering order (F1), placement quality and anchors (F3), the
review viewer's on-screen marker (`viewer.js`, a fixed 11 screen-px affordance,
zoom-invariant by design).

## 2. Decisions taken in the brainstorm

1. **Strokes: circle 1.75 pt, leader 1.25 pt** by default ("slightly less thick
   than 2.0 / 1.5, to keep it lightweight", operator). Radius 9 pt and number
   10 pt stay at the reference format.
2. **A deployment setting**, not a UI control: defaults in code, overridable per
   instance by environment variables. One client per deployment, so one style.
3. **Square-root scaling with the sheet's short side**: factor =
   √(short side ÷ reference short side), clamped to [0.75, 2], applied to radius,
   both strokes and the font alike (the balloon keeps its shape). It follows how
   ISO 3098 lettering grows across formats (≈ √2 per two format steps), and it
   depends only on the page size, which placement and export both know.
4. **Reference format: A3, provisional.** The operator checks one returned
   drawing's page format in a PDF viewer before implementation starts and the
   default is set to it (the client said the size is right THERE).

## 3. Components

### 3.1 `app/pipeline/balloon_style.py` (new, stdlib only)

* `BalloonStyle` (frozen dataclass): `radius_pt`, `circle_pt`, `leader_pt`,
  `font_pt`.
* `BASELINE_STYLE` = 9 / 1.5 / 1.0 / 10, no scaling: FROZEN, what every balloon
  before this change was drawn and placed with (mirrors `_BASELINE_CROP_KNOBS`).
* `settings()` reads the deployment settings on every call (cheap, so a test's
  monkeypatched environment applies) and is validated at boot; a blank value
  means the default:

  | variable | default | meaning |
  |---|---|---|
  | `SINDRI_BALLOON_RADIUS_PT` | 9 | radius at the reference format |
  | `SINDRI_BALLOON_CIRCLE_PT` | 1.75 | circle stroke at the reference |
  | `SINDRI_BALLOON_LEADER_PT` | 1.25 | leader stroke at the reference |
  | `SINDRI_BALLOON_FONT_PT` | 10 | number size at the reference |
  | `SINDRI_BALLOON_REF_FORMAT` | A3 | A4, A3, A2, A1 or A0 (ISO 216 short side) |
  | `SINDRI_BALLOON_SCALING` | sqrt | `sqrt` or `off` (factor 1 everywhere) |

  A non-numeric, zero or negative size, an unknown format or an unknown scaling
  mode raises one fixed sentence naming the variable (never its value), and the
  app refuses to boot, as `SINDRI_RETENTION_DAYS` does.
* `scale_factor(short_side_pt)` and `style_for_page(short_side_pt)`; a `None`
  short side means "unknown" and gives factor 1, as does a NaN, infinite or
  non-positive page size.

### 3.2 Users

* `ballooned_pdf.render_ballooned_pdf` takes the style from the page it draws
  on (`min(page.rect.width, page.rect.height)`). The number is CENTRED in the
  circle by its measured text width (`fitz.get_text_length`) instead of today's
  fixed −5/+4 offset, which already sits off-centre for two-digit numbers and
  would drift further once the font scales.
* `place.place_balloons` takes the radius from the same style; its callers pass
  the page's short side in points: `extract.py` (render size ÷ (dpi/72)), the
  scan-add endpoint (`main.py:984`, which today passes neither dpi nor page
  size) and `export_share.py`. The duplicated `_RADIUS_PT` constant goes away.
* Recording: `review.active_review_policy()` adds `balloon_style` (the four
  reference values, the reference format and the scaling mode) whenever they
  differ from `BASELINE_STYLE`, so a dump placed with the new style is never
  config-identical to an old one (`_reusable_dump`). The review header
  (`app/review/header.py`) records it too: C2 grades balloon placement in mm.
* `app/feedback/extract.py` accepts balloon radii across the scaled range
  [0.75 x 9, 2 x 9] pt (it must not import app.pipeline), so later feedback
  rounds still find our balloons.
* `read_region` (scan-add) now places at the session's `render_scale` instead
  of an assumed 300 dpi.

## 4. Data flow and edge cases

* Placement and drawing compute the same factor from the same page, with no new
  stored state.
* **Proposals placed before this change** (stored dumps, the pilot campaign)
  keep their positions and are drawn with the new style at export. On a sheet
  larger than the reference the circle grows around a position chosen for 9 pt
  and may touch nearby ink more than before. Accepted: re-placing would move
  balloons in a review the reviewer already approved.
* **Render-clamped (oversized) sheets**: the factor uses the page's true size
  in points, not the clamped pixel size.
* **Rotated pages**: `page.rect` is the displayed orientation; the short side
  does not depend on it. Known, pre-existing and out of scope: on a page with
  /Rotate the renderer's point mapping draws in unrotated coordinates, so
  balloons land in the wrong place; tracked as a follow-up.
* **Known limit, campaign drawings**: the review header's `balloon_style` is
  recorded from the SERVING instance's environment, while `campaign_build`
  placed the balloons on the operator's machine; if the two environments
  differ, C2 sees the wrong style (same as crop knobs and conventions today).
  Follow-up: record the style in `campaign.json` at build time.
* **Known limit, fallback placement**: `place.py`'s fallback offsets (gap_pt 14)
  and page-edge margin (10 px) do not scale with the factor, so on large sheets
  a fallback-placed balloon can sit closer to its callout or be clipped at the
  edge more often; the whitespace search (the usual path) already scales with
  r. Follow-up: scale gap and margin by the factor.

## 5. Tests (TDD, one task one commit)

* `tests/test_balloon_style.py`: factor exactly 1 at the reference, √ elsewhere,
  clamped at both ends; defaults; every variable read; each invalid value raises
  the fixed sentence; `off` gives 1; `BASELINE_STYLE` is today's numbers.
* `tests/test_ballooned_pdf.py`: render onto synthetic blank A4 and A1 pages and
  read back with PyMuPDF (`get_drawings`, text extraction): circle and leader
  widths and the radius match the page's style; a two-digit number's text box is
  centred in the circle within a small tolerance.
* Placement: on a synthetic A1 page no placed balloon's SCALED circle touches
  ink or another balloon; with no page size the output is identical to today.
* Recording: `balloon_style` present in `active_review_policy()` and the review
  header; absent when the settings equal the baseline.
* `tests/conftest.py` clears every `SINDRI_BALLOON_*` variable, so a
  developer's shell cannot change test results.

## 6. Verification beyond the suite

No eval metric reads balloon positions or strokes, so F2 needs no train/dev/test
pricing. Instead: (1) before implementation, the operator confirms the reference
format; (2) after merge, the operator exports two or three drawings of different
formats (including one returned to the client) and looks at them; (3)
`docs/deploy/vps.md` lists the new settings.
