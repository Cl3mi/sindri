# Balloon Style Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thicker balloon strokes as a deployment setting, with the whole balloon scaled by the square root of the sheet's short side so it stays proportional across formats (feedback sub-project F2).

**Architecture:** A new stdlib-only module `app/pipeline/balloon_style.py` owns the one definition of a balloon (radius, circle stroke, leader stroke, font) and the √ scaling. The PDF renderer and the placement code both ask it for the style of the page in hand, so drawing and placement cannot disagree. Settings come from `SINDRI_BALLOON_*` environment variables, validated at boot.

**Tech Stack:** Python 3, PyMuPDF (`fitz`), pydantic, pytest.

**Spec:** `docs/superpowers/specs/2026-11-27-balloon-style-design.md`.

**Ground rules (CLAUDE.md):** test-first; one task, one commit; `git add` and `git commit` as separate Bash calls; commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; never open client PDFs or anything in the protected root (tests use synthetic pages only). Run tests with `/home/clemi/mci/sindri/.venv/bin/python -m pytest ... -p no:cacheprovider` from the worktree; full suite: `no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost <python> -m pytest -q --ignore=tests/test_vlm_verify_region.py --deselect tests/test_campaign_ops_smoke.py -p no:cacheprovider` (in a worktree, two `tests/test_title_block.py` tests fail only because the untracked `sample.pdf` fixture is absent — environmental).

## File map

| File | Change | Responsibility |
|---|---|---|
| `app/pipeline/balloon_style.py` | create | `BalloonStyle`, `BASELINE_STYLE`, settings, `scale_factor`, `style_for_page` |
| `app/pipeline/ballooned_pdf.py` | modify | draw with the page's style; centre the number |
| `app/pipeline/place.py` | modify | radius from the style; `short_side_pt` parameter |
| `app/pipeline/extract.py`, `export_share.py`, `app/main.py` | modify | pass the page's short side to placement |
| `app/batch/runtime.py` | modify | validate the settings at boot |
| `app/pipeline/review.py`, `app/review/header.py` | modify | record `balloon_style` |
| `app/feedback/extract.py` | modify | accept the scaled radius range |
| `tests/conftest.py` | modify | clear `SINDRI_BALLOON_*` |
| `tests/test_balloon_style.py` | create | style behaviour |
| `tests/test_ballooned_pdf.py`, `tests/test_place_overlap.py`, `tests/test_place_whitespace.py`, `tests/test_extract_policy.py`, `tests/review/test_header.py`, feedback reader tests | modify | as per task |
| `docs/deploy/vps.md` | modify | list the settings |

---

### Task 1: The style module

**Files:** Create `app/pipeline/balloon_style.py`, `tests/test_balloon_style.py`; modify `tests/conftest.py`.

- [ ] **Step 1: Make the suite immune to a developer's shell** — in `tests/conftest.py`, inside `_isolated_runtime`, after the `SINDRI_ALLOW_NEW_SALT` line, add:

```python
    # Balloon style is a deployment setting (app/pipeline/balloon_style.py);
    # an exported SINDRI_BALLOON_* in a developer's shell must not change what
    # any test draws or places.
    for name in list(os.environ):
        if name.startswith("SINDRI_BALLOON_"):
            monkeypatch.delenv(name, raising=False)
```

(Add `import os` at the top of `tests/conftest.py` if it is not imported yet.)

- [ ] **Step 2: Write the failing tests** — create `tests/test_balloon_style.py`:

```python
"""One definition of how a balloon looks (feedback round 1, F2): thicker
strokes than before, a deployment setting, and the whole balloon scaled by the
square root of the sheet's short side so it stays proportional across formats.
Spec: docs/superpowers/specs/2026-11-27-balloon-style-design.md."""
import math

import pytest

from app.pipeline import balloon_style as bs

A4, A3, A1 = 595.28, 841.89, 1683.78   # ISO 216 short sides in PDF points


def test_baseline_is_the_style_before_this_change():
    """FROZEN: what every balloon before F2 was drawn and placed with."""
    assert bs.BASELINE_STYLE == bs.BalloonStyle(9.0, 1.5, 1.0, 10.0)


def test_defaults_at_the_reference_format():
    s = bs.style_for_page(A3)
    assert (s.radius_pt, s.circle_pt, s.leader_pt, s.font_pt) == (
        9.0, 1.75, 1.25, 10.0)


def test_square_root_scaling_and_clamp():
    assert bs.scale_factor(A3) == pytest.approx(1.0)
    assert bs.scale_factor(A1) == pytest.approx(math.sqrt(A1 / A3))
    assert bs.scale_factor(A4) == pytest.approx(math.sqrt(A4 / A3))
    assert bs.scale_factor(10 * A1) == 2.0
    assert bs.scale_factor(A3 / 10) == 0.75


def test_every_value_scales_together():
    s, f = bs.style_for_page(A1), bs.scale_factor(A1)
    assert (s.radius_pt, s.circle_pt, s.leader_pt, s.font_pt) == pytest.approx(
        (9.0 * f, 1.75 * f, 1.25 * f, 10.0 * f))


def test_unknown_page_size_means_factor_one():
    assert bs.scale_factor(None) == 1.0


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_RADIUS_PT", "10")
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "2")
    monkeypatch.setenv("SINDRI_BALLOON_LEADER_PT", "1.5")
    monkeypatch.setenv("SINDRI_BALLOON_FONT_PT", "11")
    monkeypatch.setenv("SINDRI_BALLOON_REF_FORMAT", "A4")
    s = bs.style_for_page(A4)
    assert (s.radius_pt, s.circle_pt, s.leader_pt, s.font_pt) == (10, 2, 1.5, 11)


def test_scaling_off_gives_factor_one_everywhere(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_SCALING", "off")
    assert bs.scale_factor(A1) == 1.0


@pytest.mark.parametrize("name,value", [
    ("SINDRI_BALLOON_RADIUS_PT", "abc"), ("SINDRI_BALLOON_CIRCLE_PT", "0"),
    ("SINDRI_BALLOON_LEADER_PT", "-1"), ("SINDRI_BALLOON_FONT_PT", "nan"),
    ("SINDRI_BALLOON_REF_FORMAT", "B5"), ("SINDRI_BALLOON_SCALING", "linear")])
def test_an_invalid_setting_is_refused_by_name_never_by_value(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(bs.BalloonStyleError) as e:
        bs.settings()
    assert name in str(e.value) and value not in str(e.value)


def test_module_stays_stdlib_only():
    """place.py is pure geometry and app.eval may import it; no fitz/cv2."""
    src = open(bs.__file__, encoding="utf-8").read()
    assert "fitz" not in src and "cv2" not in src and "numpy" not in src
```

- [ ] **Step 3: Run** `<python> -m pytest tests/test_balloon_style.py -q -p no:cacheprovider` — expected: collection ERROR, `No module named 'app.pipeline.balloon_style'`.

- [ ] **Step 4: Implement** — create `app/pipeline/balloon_style.py`:

```python
"""How a balloon looks: the one definition the PDF renderer and the placement
code share, so a balloon is never drawn bigger than the space placement kept
free for it.

Feedback round 1 (F2): the client wanted a slightly thicker circle and leader,
ideally a setting, and the size proportional on every sheet format. Values are
set at the REFERENCE format and scaled by sqrt(short side / reference short
side), clamped to [0.75, 2]: drawing lettering grows roughly sqrt(2) per two
ISO format steps (ISO 3098), not in proportion to the sheet. Design:
docs/superpowers/specs/2026-11-27-balloon-style-design.md.

Stdlib only: place.py is pure geometry, and importing fitz here would drag it
into every placement caller."""
import math
import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class BalloonStyle:
    radius_pt: float
    circle_pt: float
    leader_pt: float
    font_pt: float


# FROZEN: what every balloon before F2 was drawn and placed with (9 pt radius,
# 1.5 / 1.0 strokes, 10 pt number, no scaling). Recording compares against
# this, as active_crop_knobs compares against _BASELINE_CROP_KNOBS.
BASELINE_STYLE = BalloonStyle(9.0, 1.5, 1.0, 10.0)

_DEFAULTS = {"SINDRI_BALLOON_RADIUS_PT": 9.0, "SINDRI_BALLOON_CIRCLE_PT": 1.75,
             "SINDRI_BALLOON_LEADER_PT": 1.25, "SINDRI_BALLOON_FONT_PT": 10.0}
# ISO 216 short sides in PDF points (mm * 72 / 25.4).
_FORMATS = {"A4": 595.28, "A3": 841.89, "A2": 1190.55, "A1": 1683.78,
            "A0": 2383.94}
# Provisional until the operator confirms the format of the drawings the
# client called "the right size" (spec §2.4).
_DEFAULT_FORMAT = "A3"
_CLAMP = (0.75, 2.0)


class BalloonStyleError(ValueError):
    """A fixed sentence naming the variable, never its value: the message is
    printed where an agent reads it."""


@dataclass(frozen=True)
class Settings:
    style: BalloonStyle          # at the reference format
    ref_format: str
    scaling: str                 # "sqrt" or "off"


def settings() -> Settings:
    """The deployment settings, validated. Read on every call (cheap), so a
    test's monkeypatched environment applies without any cache to reset."""
    values = {}
    for name, default in _DEFAULTS.items():
        raw = os.environ.get(name)
        try:
            v = float(raw) if raw not in (None, "") else default
        except ValueError:
            raise BalloonStyleError(f"{name} must be a positive number") from None
        if not math.isfinite(v) or v <= 0:
            raise BalloonStyleError(f"{name} must be a positive number")
        values[name] = v
    ref = (os.environ.get("SINDRI_BALLOON_REF_FORMAT") or _DEFAULT_FORMAT).upper()
    if ref not in _FORMATS:
        raise BalloonStyleError(
            "SINDRI_BALLOON_REF_FORMAT must be one of A4, A3, A2, A1, A0")
    scaling = (os.environ.get("SINDRI_BALLOON_SCALING") or "sqrt").lower()
    if scaling not in ("sqrt", "off"):
        raise BalloonStyleError("SINDRI_BALLOON_SCALING must be sqrt or off")
    return Settings(BalloonStyle(values["SINDRI_BALLOON_RADIUS_PT"],
                                 values["SINDRI_BALLOON_CIRCLE_PT"],
                                 values["SINDRI_BALLOON_LEADER_PT"],
                                 values["SINDRI_BALLOON_FONT_PT"]),
                    ref, scaling)


def scale_factor(short_side_pt: Optional[float]) -> float:
    """sqrt(short side / reference short side), clamped; 1.0 when the page
    size is unknown or scaling is off, i.e. exactly the reference style."""
    s = settings()
    if short_side_pt is None or short_side_pt <= 0 or s.scaling == "off":
        return 1.0
    f = math.sqrt(short_side_pt / _FORMATS[s.ref_format])
    return min(max(f, _CLAMP[0]), _CLAMP[1])


def style_for_page(short_side_pt: Optional[float]) -> BalloonStyle:
    base, f = settings().style, scale_factor(short_side_pt)
    return BalloonStyle(base.radius_pt * f, base.circle_pt * f,
                        base.leader_pt * f, base.font_pt * f)
```

- [ ] **Step 5: Run** the same command — expected: all pass.

- [ ] **Step 6: Commit** — `git add app/pipeline/balloon_style.py tests/test_balloon_style.py tests/conftest.py`, then:

```bash
git commit -m "Add one balloon style definition, scaled with the sheet

Feedback round 1 (F2): slightly thicker strokes as a deployment setting,
and the balloon scaled by sqrt(short side / reference) so it stays
proportional across formats. BASELINE_STYLE freezes the old look.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Refuse to boot on an invalid setting

**Files:** Modify `app/batch/runtime.py` (`Runtime.from_env`); test in `tests/test_balloon_style.py`.

- [ ] **Step 1: Failing test** (append to `tests/test_balloon_style.py`):

```python
def test_runtime_refuses_to_boot_on_an_invalid_balloon_setting(monkeypatch):
    """A typo in a deployment setting must fail loudly at boot, not ship odd
    balloons on the first export (same rule as SINDRI_RETENTION_DAYS)."""
    from app.batch.runtime import Runtime
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "thick")
    with pytest.raises(bs.BalloonStyleError):
        Runtime.from_env(lambda *a, **k: None, lambda *a, **k: None)
```

- [ ] **Step 2: Run** `<python> -m pytest tests/test_balloon_style.py -q -p no:cacheprovider` — expected: the new test FAILS (no exception raised).

- [ ] **Step 3: Implement** — in `Runtime.from_env`, as its first line:

```python
        # Balloon style is a deployment setting: validate it at boot so a typo
        # fails here, not on the first export (app/pipeline/balloon_style.py).
        from app.pipeline.balloon_style import settings as _balloon_settings
        _balloon_settings()
```

- [ ] **Step 4: Run** the test file — expected: all pass.

- [ ] **Step 5: Commit** — `git add app/batch/runtime.py tests/test_balloon_style.py`, then `git commit` with subject "Refuse to boot on an invalid balloon style setting", a one-line why, and the trailer.

---

### Task 3: Draw with the page's style; centre the number

**Files:** Modify `app/pipeline/ballooned_pdf.py`; test `tests/test_ballooned_pdf.py`.

- [ ] **Step 1: Failing tests** (append to `tests/test_ballooned_pdf.py`):

```python
import pytest

from app.pipeline import balloon_style as bs


def _blank(tmp_path, w_pt, h_pt, name):
    doc = fitz.open()
    doc.new_page(width=w_pt, height=h_pt)
    p = tmp_path / name
    doc.save(p)
    doc.close()
    return p


def _drawn(out):
    doc = fitz.open(out)
    drawings, words = doc[0].get_drawings(), doc[0].get_text("words")
    doc.close()
    return drawings, words


@pytest.mark.parametrize("w,h", [(595.28, 841.89), (1683.78, 2383.94)])
def test_strokes_and_radius_follow_the_page_style(tmp_path, w, h):
    """Feedback round 1 (F2): thicker strokes, proportional on every format."""
    src = _blank(tmp_path, w, h, "blank.pdf")
    s = 300 / 72.0
    row = _row(12, (400 * s, 400 * s, 460 * s, 420 * s), (300 * s, 300 * s))
    out = tmp_path / "out.pdf"
    render_ballooned_pdf(src, [row], dpi=300, out_path=out)
    style = bs.style_for_page(min(w, h))
    drawings, _ = _drawn(out)
    widths = sorted(round(d["width"], 3) for d in drawings)
    assert widths == sorted([round(style.leader_pt, 3), round(style.circle_pt, 3)])
    circle = max(drawings, key=lambda d: d["width"])
    assert circle["rect"].width == pytest.approx(2 * style.radius_pt, abs=0.5)


def test_a_two_digit_number_is_centred_in_its_circle(tmp_path):
    src = _blank(tmp_path, 841.89, 1190.55, "blank.pdf")
    s = 300 / 72.0
    row = _row(47, (400 * s, 400 * s, 460 * s, 420 * s), (300 * s, 300 * s))
    out = tmp_path / "out.pdf"
    render_ballooned_pdf(src, [row], dpi=300, out_path=out)
    _, words = _drawn(out)
    (x0, y0, x1, y1, text, *_), = [w for w in words if w[4] == "47"]
    assert (x0 + x1) / 2 == pytest.approx(300, abs=1.0)
    assert (y0 + y1) / 2 == pytest.approx(300, abs=2.0)
```

- [ ] **Step 2: Run** `<python> -m pytest tests/test_ballooned_pdf.py -q -p no:cacheprovider` — expected: both new tests FAIL (widths 1.0/1.5; number off-centre).

- [ ] **Step 3: Implement** — in `app/pipeline/ballooned_pdf.py`: delete `_RADIUS = 9.0`, add `from app.pipeline.balloon_style import style_for_page`, and replace the drawing loop with:

```python
    # One style for the whole page: placement reserved space for exactly this
    # balloon (place.py asks balloon_style for the same page).
    style = style_for_page(min(rect.width, rect.height))
    for c in rows:
        if not c.balloon_xy or not c.target_region:
            continue
        bx, by = c.balloon_xy
        b_pt = to_pt(bx, by)
        box_pt = [v / scale for v in c.target_region]
        seg = _leader_segment(b_pt, box_pt, style.radius_pt, _MARGIN)
        if seg:
            page.draw_line(seg[0], seg[1], color=_BLUE, width=style.leader_pt)
        page.draw_circle(b_pt, style.radius_pt, color=_BLUE, width=style.circle_pt)
        # Centred by measured width: the old fixed -5/+4 offset sat off-centre
        # for two-digit numbers and would drift further as the font scales.
        label = str(c.pos)
        tw = fitz.get_text_length(label, fontsize=style.font_pt)
        page.insert_text(fitz.Point(b_pt.x - tw / 2, b_pt.y + style.font_pt * 0.35),
                         label, fontsize=style.font_pt, color=_BLUE)
```

- [ ] **Step 4: Run** the file — expected: all pass (the existing `sample_pdf` test too).

- [ ] **Step 5: Commit** — `git add app/pipeline/ballooned_pdf.py tests/test_ballooned_pdf.py`, then commit "Draw balloons with the page's style and centre the number" with a why-body and the trailer.

---

### Task 4: Placement reserves the scaled radius

**Files:** Modify `app/pipeline/place.py`, `app/pipeline/extract.py`, `export_share.py`, `app/main.py` (`read_region`); tests `tests/test_place_overlap.py`, `tests/test_place_whitespace.py`.

- [ ] **Step 1: Failing test + retire the old pin** — in `tests/test_place_overlap.py` replace `from app.pipeline.ballooned_pdf import _RADIUS` with `from app.pipeline.balloon_style import BASELINE_STYLE` and `_RADIUS` uses with `BASELINE_STYLE.radius_pt` (radius at the reference format; an unknown page size gives factor 1). Replace the body of the test that asserts `_RADIUS_PT == _RADIUS` with:

```python
    """place.py and ballooned_pdf.py used to carry two copies of 9 pt; both
    now ask balloon_style for the page in hand, so they cannot drift."""
    import app.pipeline.place as place
    assert not hasattr(place, "_RADIUS_PT")
```

Do the same import swap in `tests/test_place_whitespace.py`. Then append to `tests/test_place_overlap.py`:

```python
def test_a_large_sheet_reserves_the_scaled_radius():
    """On an A1 sheet the drawn balloon is sqrt(A1/A3) bigger; placement must
    keep that much space free or balloons overlap callouts again."""
    from app.pipeline import balloon_style as bs
    a1 = 1683.78
    r_px = bs.style_for_page(a1).radius_pt * 300 / 72.0
    chars = [_char((500, 500, 560, 520), pos=1), _char((500, 560, 560, 580), pos=2)]
    place_balloons(chars, dpi=300, short_side_pt=a1)
    for c in chars:
        for o in chars:
            assert not _hits_box(c.balloon_xy, o.target_region, r=r_px)
```

- [ ] **Step 2: Run** `<python> -m pytest tests/test_place_overlap.py tests/test_place_whitespace.py -q -p no:cacheprovider` — expected: FAIL (`unexpected keyword argument 'short_side_pt'`, and `_RADIUS_PT` still exists).

- [ ] **Step 3: Implement**
  * `app/pipeline/place.py`: delete the `_RADIUS_PT = 9.0` block and its comment; add `from app.pipeline.balloon_style import style_for_page`; add parameter `short_side_pt: float = None` to `place_balloons` (document it: "the page's short side in PDF points; None = unknown = the reference style") and replace `r = _RADIUS_PT * dpi / 72.0` (and its comment) with:

```python
    # The marker is drawn with balloon_style's radius for this page, so its
    # footprint in image space scales with the render dpi exactly as the gap
    # does, and with the sheet exactly as the drawn circle does.
    r = style_for_page(short_side_pt).radius_pt * dpi / 72.0
```

  * `app/pipeline/extract.py` (both `place_balloons` calls): add `short_side_pt=min(render.width, render.height) / render.scale`.
  * `export_share.py` (both calls): add `short_side_pt=min(page_w_px, page_h_px) / scale` using the render it already has — read the variable names at lines 100-127 first; the page render there is the one `ink` was built from.
  * `app/main.py` `read_region`: the session's `result.json` holds `render_scale` (pixels per PDF point). Before `place_balloons([c])`, read it and pass both:

```python
    # The page image was rendered at the session's render_scale (possibly
    # clamped for a large sheet), not at a fixed 300 dpi.
    meta = json.loads((work / "result.json").read_text(encoding="utf-8"))
    rs = meta.get("render_scale") or 300 / 72.0
    place_balloons([c], dpi=rs * 72.0, short_side_pt=min(w, h) / rs)
```

  (`w, h` are the page image size read earlier in the function; check `json` is imported in `app/main.py`.)

- [ ] **Step 4: Run** `<python> -m pytest tests/test_place_overlap.py tests/test_place_whitespace.py tests/test_place.py tests/test_api.py -q -p no:cacheprovider` — expected: all pass. If a `read_region` API test has no `result.json` in its session dir, the `or 300 / 72.0` fallback must not be reached through a missing file: make the read tolerant (`meta = json.loads(...) if (work / "result.json").is_file() else {}`) and say so in the commit body.

- [ ] **Step 5: Commit** — `git add app/pipeline/place.py app/pipeline/extract.py export_share.py app/main.py tests/test_place_overlap.py tests/test_place_whitespace.py`, then commit "Reserve the scaled balloon radius when placing" with a why-body (the scan-add endpoint also stops assuming 300 dpi) and the trailer.

---

### Task 5: Record the style

**Files:** Modify `app/pipeline/review.py` (`active_review_policy`), `app/review/header.py` (pipeline block); tests `tests/test_extract_policy.py`, `tests/review/test_header.py`.

- [ ] **Step 1: Failing tests** — append to `tests/test_extract_policy.py`:

```python
def test_run_config_records_the_balloon_style(monkeypatch):
    """Placement depends on the style, so a dump placed with it must never be
    config-identical to one placed before (_reusable_dump)."""
    from app.pipeline import balloon_style as bs
    pol = active_review_policy()
    assert pol["balloon_style"] == {"radius_pt": 9.0, "circle_pt": 1.75,
                                    "leader_pt": 1.25, "font_pt": 10.0,
                                    "ref_format": "A3", "scaling": "sqrt"}
```

and to `tests/review/test_header.py` a test that the header's `pipeline` block carries the same dict under `balloon_style` (copy the construction used by the existing `conventions` header test in that file). If `test_no_active_rules_leaves_run_config_as_it_was` in `tests/test_extract_policy.py` asserts an exact dict, add `monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "1.5")`, `..._LEADER_PT "1.0"` and `..._SCALING "off"` there so it still describes a baseline run.

- [ ] **Step 2: Run** `<python> -m pytest tests/test_extract_policy.py tests/review/test_header.py -q -p no:cacheprovider` — expected: the new tests FAIL with `KeyError: 'balloon_style'`.

- [ ] **Step 3: Implement** — add to `app/pipeline/balloon_style.py`:

```python
def recorded() -> Optional[dict]:
    """The style for RunConfig.extra / the review header; None when it is
    exactly BASELINE_STYLE with scaling off, i.e. what every older dump used."""
    s = settings()
    if s.style == BASELINE_STYLE and s.scaling == "off":
        return None
    return {"radius_pt": s.style.radius_pt, "circle_pt": s.style.circle_pt,
            "leader_pt": s.style.leader_pt, "font_pt": s.style.font_pt,
            "ref_format": s.ref_format, "scaling": s.scaling}
```

In `active_review_policy()`, before `return out`:

```python
    # Balloon placement depends on the style (balloon_style.py), recorded
    # against the frozen baseline like the crop knobs.
    from app.pipeline import balloon_style
    style = balloon_style.recorded()
    if style is not None:
        out["balloon_style"] = style
```

In `app/review/header.py`'s `pipeline` dict add `"balloon_style": balloon_style.recorded(),` (import `from app.pipeline import balloon_style`; None means baseline). C2 grades placement in mm and needs to know which style placed the balloon.

- [ ] **Step 4: Run** the two files plus `tests/test_review.py` — expected: all pass; update any exact-dict expectation of `active_review_policy()` in `tests/test_review.py` to include `balloon_style` and name it in the commit body.

- [ ] **Step 5: Commit** — stage the four files, commit "Record the balloon style in RunConfig and the review header" with a why-body and the trailer.

---

### Task 6: The feedback reader accepts scaled balloons

**Files:** Modify `app/feedback/extract.py`; its tests (find with `grep -rln "BALLOON_RADIUS" tests/`).

The reader finds OUR balloons on the PDFs the client returns by their 9 pt radius (`BALLOON_RADIUS`, ± `RADIUS_TOL`). From F2 on, a returned drawing carries balloons of radius 9 × factor, factor in [0.75, 2]. `app/feedback` must not import `app.pipeline`, so it accepts that range instead of recomputing the factor.

- [ ] **Step 1: Failing test** — in the reader's test file, add a test that draws one blue balloon of radius 13.5 pt (and one of 7 pt) with the helpers that file already uses, and asserts both are found as balloons; and one of radius 30 pt (outside the range) that is NOT. Use the existing test that draws a 9 pt balloon as the template.

- [ ] **Step 2: Run** the reader's tests — expected: the 13.5 pt balloon is not found.

- [ ] **Step 3: Implement** — in `app/feedback/extract.py` replace the single-radius check `abs(c[2] - BALLOON_RADIUS) <= RADIUS_TOL` with a range:

```python
# Balloons scale with the sheet since F2 (app/pipeline/balloon_style.py:
# 9 pt at the reference format, factor clamped to [0.75, 2]). This package
# must not import app.pipeline, so it accepts the whole range; the blue
# colour test still keeps other circles out.
BALLOON_RADIUS_RANGE = (BALLOON_RADIUS * 0.75, BALLOON_RADIUS * 2.0)
```

and the check becomes `BALLOON_RADIUS_RANGE[0] - RADIUS_TOL <= c[2] <= BALLOON_RADIUS_RANGE[1] + RADIUS_TOL`. Add `"BALLOON_RADIUS_RANGE"` to the `thresholds` dict next to `BALLOON_RADIUS` (line ~32), so every reader output records it.

- [ ] **Step 4: Run** the reader's tests — expected: all pass.

- [ ] **Step 5: Commit** — stage the two files, commit "Let the feedback reader find balloons at any scaled radius" with a why-body and the trailer.

---

### Task 7: Document the settings; full verification

**Files:** Modify `docs/deploy/vps.md`, `docs/superpowers/specs/2026-11-27-balloon-style-design.md`.

- [ ] **Step 1:** In `docs/deploy/vps.md`, in the section that lists environment variables (find it with `grep -n "SINDRI_" docs/deploy/vps.md`), add the six `SINDRI_BALLOON_*` variables with their defaults and one line each, copied from the spec §3.1 table, plus: "An invalid value refuses the boot. `SINDRI_BALLOON_REF_FORMAT` is the format on which the client judged the size right."

- [ ] **Step 2:** In the spec, add a bullet to §3.2: "`app/feedback/extract.py` accepts balloon radii across the scaled range [0.75 × 9, 2 × 9] pt (it must not import app.pipeline), so later feedback rounds still find our balloons."

- [ ] **Step 3:** Run the full suite (command in the header). Expected: all pass except the two environmental `test_title_block.py` failures in a worktree.

- [ ] **Step 4: Commit** — stage both docs, commit "Document the balloon style settings" with the trailer.

---

## Self-review notes

- Spec coverage: §2.1-2.3 → Task 1; boot refusal → Task 2; §3.2 renderer + centring → Task 3; placement + three callers → Task 4; recording → Task 5; feedback reader (found while planning) → Task 6; §6 docs → Task 7. Reference format A3 is provisional (spec §2.4); changing it is the one-line `_DEFAULT_FORMAT` edit plus the expectation in `test_run_config_records_the_balloon_style`.
- Names used across tasks: `BalloonStyle`, `BASELINE_STYLE`, `BalloonStyleError`, `settings()`, `scale_factor()`, `style_for_page()`, `recorded()`; `place_balloons(..., short_side_pt=...)`.
