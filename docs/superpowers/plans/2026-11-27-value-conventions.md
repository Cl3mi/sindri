# Value-Column Conventions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make nominal / O-TOL / U-TOL follow the client's stated conventions (feedback round 1), name the general-tolerance standard in the export, and measure every rule on train/dev/test before it ships.

**Architecture:** A new stdlib-only module `app/pipeline/conventions.py` holds named rules that `parse_value` runs last on the plain-dimension path; `BASELINE` reproduces today, `ACTIVE` is the new behaviour and is recorded in `RunConfig.extra`. `app/eval/reparse.py` prices each rule as two fresh parses (baseline vs baseline+rule) against gold, including a newly-unflagged-wrong damage counter. A second stdlib-only module finds the general-tolerance standard in the title block for the Excel export.

**Tech Stack:** Python 3, pydantic models, openpyxl, pytest. No GPU.

**Spec:** `docs/superpowers/specs/2026-11-27-value-conventions-design.md` (read §3 and §7 first).

**Ground rules for this repo (CLAUDE.md):**
- Never touch `~/sindri-client-data` except through `python -m app.eval.runner <subcommand>`, run bare (no pipes, no `&&`, no redirection). Never read `*.pdf`, spreadsheets, `*.gold.json`, `*.pred.json`, `*.report.json`.
- Run tests with `.venv/bin/python -m pytest ...`. Behind a proxy set `no_proxy=127.0.0.1,localhost` in the environment; ignore `tests/test_vlm_verify_region.py` if torch is missing.
- Commit trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. One task, one commit. `git add` and `git commit` as separate Bash calls.
- Committed docs carry counts only, never client values.

## File map

| File | Change | Responsibility |
|---|---|---|
| `app/pipeline/conventions.py` | create | named value rules, `BASELINE`, `ACTIVE`, `apply` |
| `app/pipeline/parser.py` | modify | `conventions=` parameter, call `apply`, drop inline radius-MAX, add ⌓ |
| `app/eval/normalize.py` | modify | `angle`/`winkel` → `Angle` |
| `app/pipeline/review.py` | modify | record `conventions` in `active_review_policy()` |
| `app/pipeline/tolerance_standard.py` | create | `find_standard(fields)` |
| `app/excel.py` | modify | general-tolerance row in the Title Block sheet |
| `app/eval/reparse.py` | modify | gate on recorded conventions; per-rule breakdown; standard coverage |
| `tests/test_conventions.py` | create | rule behaviour |
| `tests/test_tolerance_standard.py` | create | standard detection |
| `tests/test_parser.py`, `tests/test_excel.py`, `tests/eval/test_normalize.py`, `tests/eval/test_reparse.py`, `tests/test_extract_policy.py` | modify | as per task |
| `docs/plans/2026-11-27-value-conventions-registration.md` | create | predictions before pricing |
| `docs/plans/2026-11-27-value-conventions-result.md`, `EXPERIMENTS.md`, `CLAUDE.md` | create/modify | result, log, durable summary |

---

### Task 1: Conventions module with the baseline rule, wired into the parser

Moves today's radius-MAX rule (`parser.py:156-158`) into the module unchanged. `ACTIVE` equals `BASELINE` at the end of this task, so behaviour is identical.

**Files:**
- Create: `app/pipeline/conventions.py`
- Modify: `app/pipeline/parser.py` (top imports; `parse_value` signature; lines 156-160)
- Test: `tests/test_conventions.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_conventions.py`:

```python
"""Client value conventions (feedback round 1, sub-project A).

The client's report macro reads O-TOL / U-TOL / nominal literally, so these
rules decide what each column MEANS. Design and the reasons for each rule:
docs/superpowers/specs/2026-11-27-value-conventions-design.md."""
import pytest

from app.pipeline import conventions as conv
from app.pipeline.parser import parse_value


def _cols(c):
    return (c.nominal, c.upper_tol, c.lower_tol)


def test_baseline_keeps_todays_radius_max():
    """BASELINE is the frozen pre-change behaviour; the reparse gate needs it
    to reproduce every dump predicted before this change."""
    c = parse_value("R0,5 MAX", conventions=conv.BASELINE)
    assert _cols(c) == ("0,5", "0", "")


def test_unknown_rule_name_is_refused():
    with pytest.raises(ValueError):
        parse_value("5", conventions=("no_such_rule",))


def test_number_pattern_matches_the_parsers():
    """conventions cannot import parser (parser imports it), so the token
    pattern is duplicated; this keeps the two from drifting."""
    from app.pipeline import parser
    assert conv._NUM_RE.pattern == parser._NUM_RE.pattern
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/test_conventions.py -q`
Expected: FAIL / ERROR, `ModuleNotFoundError: No module named 'app.pipeline.conventions'`.

- [ ] **Step 3: Create the module**

Create `app/pipeline/conventions.py`:

```python
"""The client's conventions for the nominal / O-TOL / U-TOL columns.

The client builds a report macro on our Excel export, so each column must mean
exactly what their report expects (feedback round 1, 2026-11-26; design in
docs/superpowers/specs/2026-11-27-value-conventions-design.md). Every rule is
NAMED so `score --reparse-check` can price it alone and `RunConfig.extra`
can record which ones produced a dump.

Rules read the TOKENS of `body` (the read with its Ø/R prefix stripped), not
the fields parse_value already filled: the parser has already put a lone
negative tolerance into upper_tol by then, which is the very bug the client
reported. Each rule is `fn(c, body) -> None` and mutates `c`.

Stdlib + models only, and never imports parser: parser imports this."""
import re
from typing import Callable, Dict, List, Sequence, Tuple

from app.models import Characteristic

# Same pattern as parser._NUM_RE (test_number_pattern_matches_the_parsers).
_NUM_RE = re.compile(r"[+\-±]?\d+(?:[.,]\d+)?")

Rule = Callable[[Characteristic, str], None]


def _norm(tok: str) -> str:
    """Period decimal -> comma, as parser._norm."""
    return tok.replace(".", ",")


def _radius_max(c: Characteristic, body: str) -> None:
    # Today's parser.py rule, moved unchanged: a radius printed "MAX" with no
    # tolerance has upper tol 0. BASELINE only; max_limit generalises it.
    if c.char_type == "Radius" and c.upper_tol == "" and "MAX" in body.upper():
        c.upper_tol = "0"


RULES: Tuple[Tuple[str, Rule], ...] = (
    ("radius_max", _radius_max),
)
_BY_NAME: Dict[str, Rule] = dict(RULES)

# FROZEN: what parse_value did before this module existed. Never edit it; a
# dump without RunConfig.extra["conventions"] was produced by exactly this.
BASELINE: Tuple[str, ...] = ("radius_max",)
ACTIVE: Tuple[str, ...] = ("radius_max",)


def apply(c: Characteristic, body: str, names: Sequence[str]) -> None:
    """Run the named rules in RULES order (the order is the contract, not the
    order of `names`)."""
    unknown = sorted(set(names) - set(_BY_NAME))
    if unknown:
        raise ValueError(f"unknown convention rule(s): {unknown}")
    for name, fn in RULES:
        if name in names:
            fn(c, body)
```

- [ ] **Step 4: Wire it into `parse_value`**

In `app/pipeline/parser.py`, below `from app.models import Characteristic` add:

```python
from app.pipeline import conventions as _conv
```

Change the signature:

```python
def parse_value(raw: str, hint: str = "", conventions=None) -> Characteristic:
    """`conventions` names the value rules to run last on the plain-dimension
    path (app/pipeline/conventions.py); None means today's ACTIVE set. The eval
    harness passes BASELINE or a single rule to price each one alone."""
```

Replace the end of the function (current lines 156-160):

```python
    # --- radius MAX convention: upper tol 0 when only nominal present ---
    if c.char_type == RADIUS and c.upper_tol == "" and "MAX" in upper:
        c.upper_tol = "0"

    return c
```

with:

```python
    # --- the client's column conventions (conventions.py) ---
    _conv.apply(c, body, _conv.ACTIVE if conventions is None else conventions)
    return c
```

- [ ] **Step 5: Run the tests**

Run: `.venv/bin/python -m pytest tests/test_conventions.py tests/test_parser.py -q`
Expected: all pass (`test_radius_max` still passes through the moved rule).

- [ ] **Step 6: Commit**

```bash
git add app/pipeline/conventions.py app/pipeline/parser.py tests/test_conventions.py
```
```bash
git commit -m "Move parse_value's radius-MAX rule into a named conventions module

The client's feedback states several column conventions; each will be a
named rule so reparse-check can price it alone and RunConfig can record it.
BASELINE freezes today's behaviour so old dumps still reproduce.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: `single_tolerance` — the O-TOL bug

**Files:**
- Modify: `app/pipeline/conventions.py`
- Test: `tests/test_conventions.py`

- [ ] **Step 1: Write the failing tests** (append to `tests/test_conventions.py`)

```python
# --- one printed tolerance: the other one is 0 (client rule 1) ---------------

def test_a_lone_negative_tolerance_goes_to_the_lower_column():
    """The bug the client saw: '5 -0,1' landed in O-TOL."""
    assert _cols(parse_value("5 -0,1")) == ("5", "0", "-0,1")


def test_a_lone_positive_tolerance_gets_a_zero_lower():
    assert _cols(parse_value("5 +0,1")) == ("5", "0,1", "0")
    assert _cols(parse_value("Ø5.5 +0.1")) == ("5,5", "0,1", "0")


def test_the_existing_plus_x_zero_shape_is_unchanged():
    assert _cols(parse_value("Ø6,6 +0,2 0")) == ("6,6", "0,2", "0")


def test_two_tolerances_and_symmetric_are_untouched():
    for text, expected in [("20 +0,2 -0,1", ("20", "0,2", "-0,1")),
                           ("20 -0,1 -0,2", ("20", "-0,1", "-0,2")),
                           ("20 +0,2 +0,1", ("20", "0,2", "0,1")),
                           ("20 ±0,1", ("20", "0,1", "-0,1"))]:
        assert _cols(parse_value(text)) == expected, text


def test_baseline_still_reproduces_the_old_upper_column():
    assert _cols(parse_value("5 -0,1", conventions=conv.BASELINE)) == (
        "5", "-0,1", "")
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/test_conventions.py -q`
Expected: the two lone-tolerance tests FAIL (`("5", "-0,1", "")` and `("5", "0,1", "")`).

- [ ] **Step 3: Implement**

In `app/pipeline/conventions.py`, above `RULES`, add:

```python
def _split(body: str) -> Tuple[List[str], List[str]]:
    """Signed ("+x"/"-x") and unsigned numeric tokens. A "±x" token counts as
    unsigned here; the rules below never fire on a symmetric read anyway."""
    nums = _NUM_RE.findall(body)
    signed = [n for n in nums if n[0] in "+-"]
    unsigned = [n for n in nums if n[0] not in "+-"]
    return signed, unsigned


def _place_one(c: Characteristic, tok: str) -> None:
    """One printed tolerance: it goes to the column its sign names and the
    other column is 0 (client rule 1)."""
    t = _norm(tok)
    if t.startswith("-"):
        c.upper_tol, c.lower_tol = "0", t
    else:
        c.upper_tol, c.lower_tol = t.lstrip("+"), "0"


def _single_tolerance(c: Characteristic, body: str) -> None:
    # Fires only WITH a printed nominal; the nominal-less shape is edge_break,
    # so the two can never both fire.
    signed, unsigned = _split(body)
    if "±" in body or len(signed) != 1 or not unsigned:
        return
    _place_one(c, signed[0])
```

Change `RULES` and `ACTIVE`:

```python
RULES: Tuple[Tuple[str, Rule], ...] = (
    ("single_tolerance", _single_tolerance),
    ("radius_max", _radius_max),
)
```
```python
ACTIVE: Tuple[str, ...] = ("single_tolerance", "radius_max")
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/test_conventions.py tests/test_parser.py -q`
Expected: all pass, including `test_negative_single_tol_does_not_trigger_max_zero` (`"10 -0.5 0"` now gives U-TOL `-0,5`, still `!= "0"`).

- [ ] **Step 5: Run the full suite** (the parser feeds many paths)

Run: `.venv/bin/python -m pytest -q --ignore=tests/test_vlm_verify_region.py`
Expected: same pass count as before plus the new tests; only the known env failure `test_campaign_ops_smoke`. If another test asserted the old lone-negative-in-upper shape, it encoded the bug: update its expectation to the client's convention and say so in the commit body.

- [ ] **Step 6: Commit**

```bash
git add app/pipeline/conventions.py tests/test_conventions.py
```
```bash
git commit -m "Put a lone tolerance in the column its sign names, the other at 0

The client's report reads O-TOL/U-TOL literally; '5 -0,1' was exported
with -0,1 in O-TOL. One printed tolerance now fills its own column and the
other is 0, as the client stated.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: `edge_break` — signed values with no nominal

**Files:** Modify `app/pipeline/conventions.py`; Test `tests/test_conventions.py`

- [ ] **Step 1: Write the failing tests**

```python
# --- edge break, ISO 13715: nominal 0 (client rule 4) -------------------------

def test_an_edge_break_has_nominal_zero():
    assert _cols(parse_value("-0,3")) == ("0", "0", "-0,3")
    assert _cols(parse_value("+0,3")) == ("0", "0,3", "0")


def test_an_edge_break_with_two_limits_places_each_by_sign():
    assert _cols(parse_value("-0,1 +0,3")) == ("0", "0,3", "-0,1")
    assert _cols(parse_value("+0,3 -0,1")) == ("0", "0,3", "-0,1")


def test_edge_break_and_single_tolerance_never_both_fire():
    """Disjoint by construction: single_tolerance needs a nominal, edge_break
    needs none. Checked on every shape this file uses."""
    for text in ("-0,3", "+0,3", "-0,1 +0,3", "5 -0,1", "5 +0,1", "20 ±0,1"):
        signed, unsigned = conv._split(text)
        fires_single = "±" not in text and len(signed) == 1 and bool(unsigned)
        fires_edge = "±" not in text and bool(signed) and not unsigned
        assert not (fires_single and fires_edge), text
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/python -m pytest tests/test_conventions.py -q`
Expected: the two edge-break tests FAIL (today `-0,3` gives nominal `-0,3`).

- [ ] **Step 3: Implement** — add above `RULES`:

```python
def _edge_break(c: Characteristic, body: str) -> None:
    # An ISO 13715 edge callout prints only signed limits ("-0,3"); the
    # client's report wants nominal 0 with the limits in their columns.
    signed, unsigned = _split(body)
    if "±" in body or not signed or unsigned:
        return
    c.nominal = "0"
    if len(signed) == 1:
        _place_one(c, signed[0])
        return
    a, b = (_norm(t) for t in signed[:2])
    if a.startswith("-") and b.startswith("+"):
        a, b = b, a
    c.upper_tol = a.lstrip("+")
    c.lower_tol = b if b.startswith("-") else b.lstrip("+")
```

`RULES` becomes `(("edge_break", _edge_break), ("single_tolerance", _single_tolerance), ("radius_max", _radius_max))`; `ACTIVE = ("edge_break", "single_tolerance", "radius_max")`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_conventions.py tests/test_parser.py -q` — expected all pass.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/conventions.py tests/test_conventions.py
```
```bash
git commit -m "Give an edge-break callout nominal 0, limits by their signs

ISO 13715 callouts print only signed limits; the client's report wants
nominal 0. Before, '-0,3' became nominal -0,3 with the same value as O-TOL.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: `min_limit` and `max_limit`

**Files:** Modify `app/pipeline/conventions.py`; Test `tests/test_conventions.py`

- [ ] **Step 1: Write the failing tests**

```python
# --- MIN / MAX limits (client rule 2; MAX mirrors it) -------------------------

def test_a_min_dimension_has_lower_zero_and_open_upper():
    assert _cols(parse_value("5 MIN")) == ("5", "", "0")
    assert _cols(parse_value("Ø5 min.")) == ("5", "", "0")


def test_a_max_dimension_has_upper_zero_and_open_lower():
    assert _cols(parse_value("5 MAX")) == ("5", "0", "")
    assert _cols(parse_value("R0,5 MAX")) == ("0,5", "0", "")


def test_min_max_leave_a_printed_tolerance_alone():
    assert _cols(parse_value("5 +0,1 MIN")) == ("5", "0,1", "0")


def test_min_inside_a_word_does_not_fire():
    assert _cols(parse_value("5 MINUTEN")) == ("5", "", "")
```

- [ ] **Step 2: Run to verify failure** — `.venv/bin/python -m pytest tests/test_conventions.py -q`; expected: MIN tests and `5 MAX` FAIL.

- [ ] **Step 3: Implement** — add above `RULES`:

```python
_MIN_RE = re.compile(r"(?<![A-Za-z])MIN(?![A-Za-z])", re.IGNORECASE)
_MAX_RE = re.compile(r"(?<![A-Za-z])MAX(?![A-Za-z])", re.IGNORECASE)


def _min_limit(c: Characteristic, body: str) -> None:
    # A MIN dimension is bounded below by its nominal and open above: U-TOL 0,
    # O-TOL empty (client rule 2, "leave the upper empty").
    if not c.upper_tol and not c.lower_tol and _MIN_RE.search(body):
        c.lower_tol = "0"


def _max_limit(c: Characteristic, body: str) -> None:
    # The mirror of MIN, for every characteristic type (radius_max did radii
    # only). The client stated MIN; MAX is the same convention reflected.
    if not c.upper_tol and not c.lower_tol and _MAX_RE.search(body):
        c.upper_tol = "0"
```

`RULES` becomes, in this order: `edge_break, single_tolerance, min_limit, max_limit, radius_max`. `ACTIVE = ("edge_break", "single_tolerance", "min_limit", "max_limit")` — `radius_max` leaves `ACTIVE` (now BASELINE only).

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_conventions.py tests/test_parser.py -q` — all pass (`test_radius_max` now via `max_limit`).

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/conventions.py tests/test_conventions.py
```
```bash
git commit -m "Fill U-TOL 0 on MIN and O-TOL 0 on MAX dimensions

Client rule: a MIN dimension has lower tolerance 0 and an open upper. MAX
mirrors it for every type and replaces the radius-only rule in ACTIVE.
These rows stop carrying no_tolerance; reparse-check prices that.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: `angle_type`

**Files:** Modify `app/pipeline/conventions.py`; Test `tests/test_conventions.py`

- [ ] **Step 1: Write the failing tests**

```python
# --- Angle is its own characteristic type (client rule 6) ---------------------

def test_a_degree_sign_makes_an_angle():
    c = parse_value("30° ±3°")
    assert c.char_type == "Angle"
    assert _cols(c) == ("30", "3", "-3")
    assert parse_value("45°").char_type == "Angle"


def test_a_diameter_with_a_degree_sign_stays_a_diameter():
    assert parse_value("Ø5 90°").char_type == "Diameter"


def test_baseline_keeps_angles_as_distance():
    assert parse_value("45°", conventions=conv.BASELINE).char_type == "Distance"
```

- [ ] **Step 2: Run to verify failure** — expected: the two Angle assertions FAIL (`Distance`).

- [ ] **Step 3: Implement** — add above `RULES`:

```python
def _angle_type(c: Characteristic, body: str) -> None:
    # The parser has no angle class, so "30° ±3°" was a Distance. The client's
    # report has an "Angle" type; the number regex already skips the "°".
    if "°" in body and c.char_type == "Distance":
        c.char_type = "Angle"
```

`RULES` first entry `("angle_type", _angle_type)`; `ACTIVE = ("angle_type", "edge_break", "single_tolerance", "min_limit", "max_limit")`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_conventions.py tests/test_parser.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/conventions.py tests/test_conventions.py
```
```bash
git commit -m "Type a read with a degree sign as Angle

The client's report has an Angle characteristic type; the parser called
every angle a Distance.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Surface profile symbol

**Files:** Modify `app/pipeline/parser.py:15-25`; Test `tests/test_parser.py`

- [ ] **Step 1: Failing test** (append to `tests/test_parser.py`)

```python
def test_surface_profile_symbol_is_recognised():
    """Client feedback round 1 names Surface profile as its own type; without
    the symbol the frame fell back to Flatness."""
    c = parse_value("⌓ 2 A B", hint="gdt")
    assert c.char_type == "Surface profile"
    assert (c.nominal, c.upper_tol, c.lower_tol) == ("0", "2", "0")
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_parser.py -q` — expected FAIL (`Flatness`).

- [ ] **Step 3: Implement** — in `_GDT_SYMBOLS` add after the `"∠"` line:

```python
    "⌓": "Surface profile",
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_parser.py tests/eval/test_reparse.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/parser.py tests/test_parser.py
```
```bash
git commit -m "Recognise the surface-profile GD&T symbol

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Scoring vocabulary for Angle

**Files:** Modify `app/eval/normalize.py` (synonym map and the "DELIBERATELY NOT MAPPED" comment); Test `tests/eval/test_normalize.py`

- [ ] **Step 1: Failing test** (append)

```python
def test_angle_labels_map_to_the_parsers_angle_type():
    """parser now emits Angle (conventions.angle_type). Both words were already
    in _DIMENSION_WORDS, so this cannot change which gold rows are scored --
    test_the_synonym_map_never_widens_which_gold_rows_are_scored still pins
    the size. 'Winkligkeit' is angularity and stays unmapped."""
    from app.eval.normalize import char_type_equal, canon_char_type
    assert char_type_equal("Winkel", "Angle")
    assert char_type_equal("angle", "Angle")
    assert canon_char_type("Winkligkeit") != "Angle"
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/eval/test_normalize.py -q` — expected FAIL on `Winkel`.

- [ ] **Step 3: Implement** — in `CHAR_TYPE_SYNONYMS`, after the `parallelität` lines add:

```python
    # parser emits Angle since the value conventions (2026-11-27). Both words
    # were already in _DIMENSION_WORDS, so n_gold does not move.
    "angle": "Angle", "winkel": "Angle",
```

and in the "DELIBERATELY NOT MAPPED" comment replace the `winkel/angle/winkligkeit` bullet with:

```python
    #   winkligkeit
    #     -- angularity, not angle; "Rechtwinkligkeit" is perpendicularity.
    #        winkel/angle ARE mapped above since the parser emits Angle.
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/eval/test_normalize.py -q` — all pass, including the size pin (59).

- [ ] **Step 5: Commit**

```bash
git add app/eval/normalize.py tests/eval/test_normalize.py
```
```bash
git commit -m "Score gold's Winkel/Angle labels against the new Angle type

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Record the active conventions in RunConfig

**Files:** Modify `app/pipeline/review.py` (`active_review_policy`); Test `tests/test_extract_policy.py`

- [ ] **Step 1: Failing test + fix the exact-equality test**

Append to `tests/test_extract_policy.py`:

```python
def test_run_config_records_the_conventions(monkeypatch):
    """A dump made with the new column rules must never be mistaken for one
    made without them (_reusable_dump compares the whole RunConfig)."""
    from app.pipeline import conventions as conv
    pol = active_review_policy()
    assert pol["conventions"] == list(conv.ACTIVE)
    monkeypatch.setattr(conv, "ACTIVE", conv.BASELINE)
    assert "conventions" not in active_review_policy()
```

In `test_no_active_rules_leaves_run_config_as_it_was`, add before the assert:

```python
    from app.pipeline import conventions as conv
    monkeypatch.setattr(conv, "ACTIVE", conv.BASELINE)
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_extract_policy.py -q` — expected: the new test FAILS (`KeyError: 'conventions'`).

- [ ] **Step 3: Implement** — in `active_review_policy()`, before `return out`:

```python
    # Value conventions (conventions.py), recorded against the FROZEN baseline
    # like the crop knobs: every dump without this key was parsed by BASELINE.
    from app.pipeline import conventions as conv
    if tuple(conv.ACTIVE) != tuple(conv.BASELINE):
        out["conventions"] = list(conv.ACTIVE)
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_extract_policy.py tests/test_plain_rect.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/review.py tests/test_extract_policy.py
```
```bash
git commit -m "Record the active value conventions in RunConfig.extra

Without it a dump predicted with the new rules is config-identical to every
stored dump and _reusable_dump could reuse straight across the change.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Find the general-tolerance standard

**Files:** Create `app/pipeline/tolerance_standard.py`; Test `tests/test_tolerance_standard.py`

- [ ] **Step 1: Failing tests** — create `tests/test_tolerance_standard.py`:

```python
"""The export names the general-tolerance standard the title block cites and
never computes values from it (spec §2.1: 45 of 93 untoleranced reads carry a
different printed tolerance the read lost)."""
from app.models import TitleField
from app.pipeline.tolerance_standard import find_standard


def _f(label="", value=""):
    return TitleField(label=label, value=value)


def test_finds_iso_2768_as_printed():
    fields = [_f("Scale", "1:1"), _f("Allgemeintoleranz", "DIN ISO 2768-mK")]
    assert find_standard(fields) == "DIN ISO 2768-mK"


def test_finds_other_standards_and_spacing_variants():
    assert find_standard([_f(value="ISO2768-f")]) == "ISO2768-f"
    assert find_standard([_f(value="DIN 7168 mittel")]) == "DIN 7168 mittel"
    assert find_standard([_f(value="ISO 22081")]) == "ISO 22081"


def test_a_standard_in_the_label_cell_is_found_too():
    assert find_standard([_f(label="Tolerierung ISO 2768-m", value="")]) == \
        "Tolerierung ISO 2768-m"


def test_no_standard_is_an_empty_string_never_a_guess():
    assert find_standard([_f("Material", "S235"), _f("Scale", "2:1")]) == ""
    assert find_standard([]) == ""


def test_module_is_light_enough_for_the_eval_package():
    """app.eval imports this; it must not pull in cv2/numpy."""
    import app.pipeline.tolerance_standard as m
    src = open(m.__file__, encoding="utf-8").read()
    assert "cv2" not in src and "numpy" not in src
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_tolerance_standard.py -q` — expected ERROR (module missing).

- [ ] **Step 3: Implement** — create `app/pipeline/tolerance_standard.py`:

```python
"""Which general-tolerance standard a drawing's title block cites.

The client's convention is that untoleranced dimensions take the general
tolerance; the export NAMES the standard and never computes values from it
(docs/superpowers/specs/2026-11-27-value-conventions-design.md §2.1). Not to
be confused with app/eval/general_tolerance.py, the killed fill experiment,
which the pipeline must never import.

Stdlib only: app/eval/reparse.py counts coverage with it."""
import re
from typing import Iterable

from app.models import TitleField

_STANDARD_RE = re.compile(r"(ISO\s*2768|DIN\s*7168|ISO\s*22081)", re.IGNORECASE)


def find_standard(fields: Iterable[TitleField]) -> str:
    """The first title-block cell (value, then label) naming a known
    general-tolerance standard, returned as printed; "" when none does."""
    for f in fields:
        for text in (f.value, f.label):
            if text and _STANDARD_RE.search(text):
                return " ".join(text.split())
    return ""
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_tolerance_standard.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/tolerance_standard.py tests/test_tolerance_standard.py
```
```bash
git commit -m "Find the general-tolerance standard a title block cites

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: General-tolerance row in the Excel export

**Files:** Modify `app/excel.py` (`_write_title_block_sheet`, `write_workbook`); Test `tests/test_excel.py`

- [ ] **Step 1: Failing tests** — in `tests/test_excel.py`:

Update `test_workbook_has_title_block_sheet`: the fields now start at row 3, so change its last two asserts to

```python
    assert ws.cell(3, 1).value == "Sheet" and ws.cell(3, 3).value == "1/1"
    assert ws.cell(4, 2).value == "Maßstab"
```

Replace `test_workbook_omits_title_block_sheet_when_empty` with:

```python
def test_workbook_omits_title_block_sheet_when_none(tmp_path):
    from app.excel import write_workbook
    out = tmp_path / "wb.xlsx"
    write_workbook([], out, title_block=None)
    assert "Title Block" not in load_workbook(out).sheetnames


def test_general_tolerance_row_names_the_standard(tmp_path):
    """The client's macro reads the general tolerance from a fixed row."""
    from app.excel import write_workbook
    fields = [TitleField(label="Allgemeintoleranz", value="ISO 2768-mK")]
    out = tmp_path / "wb.xlsx"
    write_workbook([], out, title_block=fields)
    ws = load_workbook(out)["Title Block"]
    assert [ws.cell(2, c).value for c in (1, 2, 3)] == [
        "General tolerance", "Allgemeintoleranz", "ISO 2768-mK"]


def test_general_tolerance_row_is_empty_not_guessed(tmp_path):
    from app.excel import write_workbook
    out = tmp_path / "wb.xlsx"
    write_workbook([], out, title_block=[])
    ws = load_workbook(out)["Title Block"]
    assert ws.cell(2, 1).value == "General tolerance"
    assert ws.cell(2, 3).value is None
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_excel.py -q` — expected FAIL on the new/updated tests.

- [ ] **Step 3: Implement** — in `app/excel.py` add `from app.pipeline.tolerance_standard import find_standard` to the imports, then replace `_write_title_block_sheet` with:

```python
def _write_title_block_sheet(ws, fields) -> None:
    headers = ["Label (EN)", "Label (DE)", "Value"]
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(1, col, h)
        cell.font = Font(bold=True)
        cell.alignment = _center
        cell.border = _border
    # Fixed row 2 for the client's report macro: the general-tolerance standard
    # as printed, empty when none was found -- never a computed value (spec §2.1).
    ws.cell(2, 1, "General tolerance")
    ws.cell(2, 2, "Allgemeintoleranz")
    ws.cell(2, 3, find_standard(fields) or None)
    for i, f in enumerate(fields, start=3):
        ws.cell(i, 1, f.label_en)
        ws.cell(i, 2, f.label_de)
        ws.cell(i, 3, f.value)
    for col, w in enumerate([22, 22, 40], start=1):
        ws.column_dimensions[chr(64 + col)].width = w
```

and in `write_workbook` change `if title_block:` to `if title_block is not None:`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_excel.py tests/batch -q` — all pass. If a batch/export test asserted the Title Block sheet is absent for an empty title block, update it: the batch export always passes a list, so the row is now always present (spec §3.5).

- [ ] **Step 5: Commit**

```bash
git add app/excel.py tests/test_excel.py
```
```bash
git commit -m "Name the general-tolerance standard in a fixed export row

The client's report macro needs the general tolerance in a fixed place.
We name the standard the title block cites and never compute values.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Reparse gate parses with the dump's own conventions

Old dumps carry no `conventions` key and were parsed by `BASELINE`; new dumps record theirs. The gate (`identical == n_pairs`) must use each dump's own set, or it fails on every new dump.

**Files:** Modify `app/eval/reparse.py`; Test `tests/eval/test_reparse.py`

- [ ] **Step 1: Failing test** (append)

```python
def test_gate_reparses_an_old_dump_with_the_baseline_conventions():
    """A dump without RunConfig.extra['conventions'] predates the client's
    column rules; re-parsing it with ACTIVE would look like a parser change."""
    r = _case(dict(char_type="Distance", nominal="5", upper_tol="-0,1",
                   raw_text="5 -0,1", kind="dimension"),
              dict(char_type="Distance", nominal="5", upper_tol="0",
                   lower_tol="-0,1"))
    assert r["identical"] == r["n_pairs"] == 1
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/eval/test_reparse.py -q` — expected FAIL (`identical` 0).

- [ ] **Step 3: Implement** — in `app/eval/reparse.py`, add `from app.pipeline import conventions as conv` to the imports and above `reparse_report`:

```python
def _dump_conventions(dump) -> tuple:
    """The conventions a dump was parsed with: recorded since 2026-11-27, and
    BASELINE by definition for every dump before (conventions.BASELINE)."""
    return tuple((dump.config.extra or {}).get("conventions", conv.BASELINE))


def _fresh(p, names):
    c = parse_value(p.raw_text or "", hint=_HINTS.get(p.kind or "", ""),
                    conventions=names)
    c.kind = p.kind      # policy_rules.no_tolerance reads the detector kind
    return c
```

In `reparse_report`, inside the `for score in scores:` loop after `dump, gold = ...` add `names = _dump_conventions(dump)`, and replace

```python
            fresh = parse_value(p.raw_text or "",
                               hint=_HINTS.get(p.kind or "", ""))
```

with

```python
            fresh = _fresh(p, names)
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/eval/test_reparse.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/eval/reparse.py tests/eval/test_reparse.py
```
```bash
git commit -m "Re-parse each dump with the conventions it was predicted under

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Per-rule breakdown with the unflagged damage counter

**Files:** Modify `app/eval/reparse.py`; Test `tests/eval/test_reparse.py`

- [ ] **Step 1: Failing tests** (append)

```python
def test_per_rule_breakdown_prices_single_tolerance():
    r = _case(dict(char_type="Distance", nominal="5", upper_tol="-0,1",
                   raw_text="5 -0,1", kind="dimension"),
              dict(char_type="Distance", nominal="5", upper_tol="0",
                   lower_tol="-0,1"))
    conv_out = r["conventions"]
    assert conv_out["conventions:single_tolerance:touched"] == 1
    assert conv_out["conventions:single_tolerance:would_fix"] == 1
    assert conv_out["conventions:single_tolerance:would_break"] == 0
    assert conv_out["conventions:min_limit:touched"] == 0
    assert conv_out["conventions:all:would_fix"] == 1


def test_unflagged_splits_by_whether_the_filled_row_is_right():
    """min_limit fills U-TOL, so no_tolerance stops flagging the row. If the
    row is then wrong, it is a NEW silent error: the damage counter."""
    right = _case(dict(char_type="Distance", nominal="5", raw_text="5 MIN",
                       kind="dimension"),
                  dict(char_type="Distance", nominal="5", lower_tol="0"))
    wrong = _case(dict(char_type="Distance", nominal="5", raw_text="5 MIN",
                       kind="dimension"),
                  dict(char_type="Distance", nominal="5", upper_tol="0,2",
                       lower_tol="0"))
    assert right["conventions"]["conventions:min_limit:unflagged_correct"] == 1
    assert right["conventions"]["conventions:min_limit:unflagged_wrong"] == 0
    assert wrong["conventions"]["conventions:min_limit:unflagged_wrong"] == 1


def test_conventions_breakdown_is_values_blind():
    import json
    r = _case(dict(char_type="Distance", nominal="5", raw_text="5 -0,1",
                   kind="dimension"),
              dict(char_type="Distance", nominal="5"))
    blob = json.dumps(r["conventions"], ensure_ascii=False)
    for leak in ("-0,1", "upper_tol", "lower_tol", "raw_text"):
        assert leak not in blob
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/eval/test_reparse.py -q` — expected FAIL (`KeyError: 'conventions'`).

- [ ] **Step 3: Implement** — add `from app.pipeline.policy_rules import FLAG_RULES` to the imports, and above `reparse_report`:

```python
_STATS = ("touched", "would_fix", "would_break",
          "unflagged_correct", "unflagged_wrong")


def _conventions_breakdown(pairs) -> Dict:
    """Each ACTIVE rule priced ALONE on top of BASELINE, plus "all". Both sides
    are FRESH parses, so a dump's older parser drift cannot leak into a rule's
    count. `unflagged_wrong` is the damage counter: a row no_tolerance flagged
    under BASELINE that the rule unflags and that is then wrong ships silently.
    Keys are namespaced so a committed digest never carries a bare field name
    (CLAUDE.md §5, the digest-key trap)."""
    no_tol = FLAG_RULES["no_tolerance"]
    arms = [(r, tuple(conv.BASELINE) + (r,)) for r in conv.ACTIVE]
    arms.append(("all", tuple(conv.ACTIVE)))
    out = {f"conventions:{name}:{s}": 0 for name, _ in arms for s in _STATS}
    for p, g in pairs:
        base = _fresh(p, conv.BASELINE)
        base_right = _matches_gold(base, g)
        for name, names in arms:
            new = _fresh(p, names)
            if _same_parse(base, new):
                continue
            k = f"conventions:{name}:"
            out[k + "touched"] += 1
            new_right = _matches_gold(new, g)
            if new_right and not base_right:
                out[k + "would_fix"] += 1
            elif base_right and not new_right:
                out[k + "would_break"] += 1
            if no_tol(base) and not no_tol(new):
                out[k + ("unflagged_correct" if new_right
                         else "unflagged_wrong")] += 1
    return out
```

In `reparse_report`, create `matched = []` next to `by_row = []`, append `matched.append((p, g))` right after `out["n_pairs"] += 1`, and before `return out` add:

```python
    out["conventions"] = _conventions_breakdown(matched)
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/eval/test_reparse.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/eval/reparse.py tests/eval/test_reparse.py
```
```bash
git commit -m "Price each value convention alone in reparse-check

Two fresh parses per rule (baseline vs baseline+rule) against gold, plus
unflagged_wrong: rows the rule takes out of no_tolerance that are then wrong,
i.e. new silent errors -- the client ranks those above everything.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: General-tolerance coverage count

**Files:** Modify `app/eval/reparse.py`; Test `tests/eval/test_reparse.py`

- [ ] **Step 1: Failing test** (append)

```python
def test_standard_coverage_never_counts_a_missing_title_block_as_not_found():
    r = _case(dict(char_type="Distance", nominal="5", raw_text="5",
                   kind="dimension"),
              dict(char_type="Distance", nominal="5"))
    assert r["general_tolerance_standard"] == {
        "found": 0, "not_found": 0, "not_measured": 1}
```

- [ ] **Step 2: Run** — expected FAIL (`KeyError`).

- [ ] **Step 3: Implement** — import `from app.pipeline.tolerance_standard import find_standard`; in `reparse_report` before `return out`:

```python
    # Counts only. A dump with no title block says nothing about the drawing,
    # so it is not_measured, never not_found (CLAUDE.md §4: defaults must not lie).
    cov = {"found": 0, "not_found": 0, "not_measured": 0}
    for score in scores:
        tb = dumps[score.doc_id].result.title_block
        if not tb:
            cov["not_measured"] += 1
        elif find_standard(tb):
            cov["found"] += 1
        else:
            cov["not_found"] += 1
    out["general_tolerance_standard"] = cov
```

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/eval/test_reparse.py -q` — all pass.

- [ ] **Step 5: Commit**

```bash
git add app/eval/reparse.py tests/eval/test_reparse.py
```
```bash
git commit -m "Count how often a stored title block names its general tolerance

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14: Full verification

- [ ] **Step 1:** `.venv/bin/python -m pytest -q --ignore=tests/test_vlm_verify_region.py` — expected: all pass except the known env failure `test_campaign_ops_smoke` (system python3 lacks PyMuPDF). Note the count.
- [ ] **Step 2:** Ask the operator to run `bash ~/.claude/hooks/test-sindri-guard.sh` in a plain terminal (inside a session it reports 33/18 falsely). Expected `51 passed, 0 failed`. No guard file was touched, so this is a sanity check only.

---

### Task 15: Register, price, decide, log

**Files:** Create `docs/plans/2026-11-27-value-conventions-registration.md`, `docs/plans/2026-11-27-value-conventions-result.md`; Modify `EXPERIMENTS.md`, `CLAUDE.md`.

- [ ] **Step 1: Register BEFORE pricing.** Write `docs/plans/2026-11-27-value-conventions-registration.md` with, per rule in `ACTIVE`: the expected `touched` range, `would_fix`, `would_break`, `unflagged_wrong` on train/dev/test, the mechanism each assumes, and the ship rule (spec §4 step 3). Required predictions: `single_tolerance` `would_break == 0` and `would_fix >= 1` on at least one split; `unflagged_wrong` is the damage counter and `touched > 0` on train shows it can move. Commit it alone (`git add` then `git commit`, message "Register predictions for the value conventions").

- [ ] **Step 2: Price on train, then dev, then test.** Each command is its own bare Bash call; the JSON block printed under the report summary is the reparse output (counts only).

```bash
python3 -m app.eval.runner score --run "$HOME/sindri-client-data/runs/r3-trainpredict" --gold "$HOME/sindri-client-data/gold" --pdfs "$HOME/sindri-client-data/corpus/originals" --max-pages 1 --dpi 300 --exclude-clamped --splits "$HOME/sindri-client-data/meta/splits.json" --split train --weights docs/eval/weights.json --name conv-reparse-train --out "$HOME/sindri-client-data/reports/conv-reparse-train.report.json" --reparse-check
```
```bash
python3 -m app.eval.runner score --run "$HOME/sindri-client-data/runs/r5-control" --gold "$HOME/sindri-client-data/gold" --pdfs "$HOME/sindri-client-data/corpus/originals" --max-pages 1 --dpi 300 --exclude-clamped --splits "$HOME/sindri-client-data/meta/splits.json" --split dev --weights docs/eval/weights.json --name conv-reparse-dev --out "$HOME/sindri-client-data/reports/conv-reparse-dev.report.json" --reparse-check
```
```bash
python3 -m app.eval.runner score --run "$HOME/sindri-client-data/runs/r5-controltest" --gold "$HOME/sindri-client-data/gold" --pdfs "$HOME/sindri-client-data/corpus/originals" --max-pages 1 --dpi 300 --exclude-clamped --splits "$HOME/sindri-client-data/meta/splits.json" --split test --weights docs/eval/weights.json --name conv-reparse-test --out "$HOME/sindri-client-data/reports/conv-reparse-test.report.json" --reparse-check
```

Check the gate in each output first: `identical == n_pairs`. If the train gate misses by exactly the rows of the 2026-10-07 Ø-zone fix (those dumps predate it, EXPERIMENTS.md 2026-10-07), note it and continue; any other miss stops the task — the reconstruction is wrong.

- [ ] **Step 3: Full derived scoring under ACTIVE, dev and test.**

```bash
python3 -m app.eval.runner score --run "$HOME/sindri-client-data/runs/r5-control" --gold "$HOME/sindri-client-data/gold" --pdfs "$HOME/sindri-client-data/corpus/originals" --max-pages 1 --dpi 300 --exclude-clamped --splits "$HOME/sindri-client-data/meta/splits.json" --split dev --weights docs/eval/weights.json --name conv-reapply-dev --out "$HOME/sindri-client-data/reports/conv-reapply-dev.report.json" --reapply-policy
```
```bash
python3 -m app.eval.runner summary "$HOME/sindri-client-data/reports/conv-reapply-dev.report.json" --out docs/eval/conv-reapply-dev-summary.json
```
```bash
python3 -m app.eval.runner compare "$HOME/sindri-client-data/reports/r5-control-scoped.report.json" "$HOME/sindri-client-data/reports/conv-reapply-dev.report.json" --out docs/eval/conv-reapply-dev-vs-r5control.json
```

Repeat the three commands for test with `r5-controltest`, `--split test`, names `conv-reapply-test`, and control report `r5-controltest-scoped.report.json`. If a control report name does not exist, `runner summary` digests in `docs/eval/` (`r5control-scoped-summary.json`) name the report; never `ls` the protected root. Expect `compare_runs` to warn "value conventions differ" (the control carries no `conventions` key, so it reads as BASELINE; the reapplied report names ACTIVE in `reapplied_policy`) and "reapplied_policy differs" — both are expected and say the delta includes the parser change. The older "review policy differs" warning is unaffected by the conventions.

- [ ] **Step 4: Decide per rule** (spec §4 step 3). For a non-zero `would_break` or `unflagged_wrong`, look at the field signatures the digest offers (counts only). If counts cannot separate gold inconsistency from a real fault, stop and ask the operator to inspect with the review deck. A rule judged faulty is removed from `ACTIVE` in its own commit, with the counts in the message; it is not patched after its price was seen.

- [ ] **Step 5: Write up.** `docs/plans/2026-11-27-value-conventions-result.md` (prediction vs measured per rule and split, decision, the derived dev/test deltas: cost, escaped_error, auto-accept precision, delivered precision, and the general-tolerance coverage counts). Append an `EXPERIMENTS.md` entry in the existing format (Config / Result / Decision / Revisit if), tagged DERIVED. Add a short paragraph to CLAUDE.md §2 stating: conventions shipped (which), recorded under `RunConfig.extra["conventions"]`, and that every dump from now on differs in config from the r5 controls. Commit the docs and the digests together (`git add` each path, then `git commit`).

---

## Self-review notes

- Spec coverage: §3.1 → Tasks 1-5; §3.2 → 6; §3.3 → 7; §3.4 → 8; §3.5 → 9, 10, 13; §3.6 → 11, 12, 15; §4 → 15; §6 → every task's tests.
- `conventions.ACTIVE` after Task 5 is `("angle_type", "edge_break", "single_tolerance", "min_limit", "max_limit")`, matching spec §3.1; `BASELINE` stays `("radius_max",)` throughout.
- `RULES` order after Task 5: `angle_type, edge_break, single_tolerance, min_limit, max_limit, radius_max`.
