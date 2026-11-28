# Ballooning Policy Rules (B1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the client's never-balloon classes (bracketed dimensions, count multipliers, revision markers, view labels, note-number lists) into gold-free drop rules that move such rows to the suggestion tray, keep material/coating/weight rows in review, and price every rule on stored dumps before any of it ships.

**Architecture:** Pure text predicates live in a new `app/pipeline/policy_classes.py`; `app/pipeline/policy_rules.py` gains seven candidate drop rules, one candidate flag rule and `DROP_REASONS`, all INACTIVE. A new eval module `app/eval/class_check.py` (`score --class-check`) prices each candidate as a third drop stage on top of a PINNED copy of today's policy and splits the matched rows it drops into policy-excluded (gold labels them as the rule's own class) and collateral. A second eval module plus an operator CLI join the rules to the client's crossed positions on the four feedback drawings. Only rules that pass their registered keep rule become `ACTIVE_DROP_STAGES[2]`.

**Tech Stack:** Python 3, pydantic, pytest. No GPU. Real-data runs are operator-run scripts.

**Spec:** `docs/superpowers/specs/2026-11-28-ballooning-policy-design.md` (read §2, §3 and §5 first).

**Ground rules for this repo (CLAUDE.md):**
- Never touch the client-data root except through `python -m app.eval.runner <subcommand>` run by the OPERATOR. The Bash tool's processes cannot see that root at all, so every real-data step below is an operator script whose counts-only outputs the agent reads afterwards. Never read `*.pdf`, spreadsheets, `*.gold.json`, `*.pred.json`, `*.report.json`.
- Work in a worktree under `.worktrees/` (git-ignored). The worktree has no `.venv`: run `/home/clemi/mci/sindri/.venv/bin/python -m pytest ...` from the worktree dir.
- Full suite: `no_proxy=127.0.0.1,localhost NO_PROXY=127.0.0.1,localhost /home/clemi/mci/sindri/.venv/bin/python -m pytest -q --ignore=tests/test_vlm_verify_region.py --deselect tests/test_campaign_ops_smoke.py -p no:cacheprovider`. Two `tests/test_title_block.py` failures inside a worktree are environmental (untracked sample fixture absent).
- `git add` and `git commit` are separate Bash calls. Trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. One task, one commit.
- No bare PDF-extension filename in any Bash command string. Committed docs and digests carry counts only, never client values or remark text.
- Each new test must FAIL on the code before its task. Reviewers check this.

## File map

| File | Change | Responsibility |
|---|---|---|
| `app/pipeline/policy_classes.py` | create | pure text predicates (bracketed, count multiplier, single letter / view label, number list, material core) |
| `app/pipeline/policy_rules.py` | modify | candidate drop rules, `material_core` flag, `POLICY_CLASS_DROPS`, `DROP_REASONS`, `drop_reasons()`; later (Task 11) stage 3, `active_drop_stages()`, the reference setting |
| `app/pipeline/extract.py` | modify | `_policy_with_suggestions(flag_rules=...)`, rule-specific tray reasons |
| `app/eval/reapply.py` | modify | `reapply_current_code(flag_rules=...)` |
| `app/eval/class_check.py` | create | `score --class-check` digest |
| `app/eval/runner.py` | modify | `--class-check`, `--class-rules`, `--class-diagnostic`, `--class-out` |
| `app/eval/feedback_class.py` | create | pure join of rule firings to the feedback drawings' crossed positions |
| `feedback_class_check.py` | create | operator CLI around `feedback_class` (opens drawings; refuses an agent session) |
| `tests/test_policy_classes.py` | create | predicate tests |
| `tests/test_policy_rules.py` | modify | rule tests |
| `tests/test_extract_policy.py` | modify | tray reason + flag_rules tests |
| `tests/eval/test_class_check.py` | create | digest tests |
| `tests/eval/test_runner_class_check.py` | create | CLI tests |
| `tests/eval/test_runner_output_hardening.py`, `tests/eval/test_runner_output_exploits.py` | modify | probe for `--class-out` |
| `tests/eval/test_feedback_class.py` | create | join tests |
| `tests/test_feedback_class_check_cli.py` | create | refusal test |
| `feedback/b1/*.sh` | create, git-ignored | operator scripts (never committed) |
| `docs/plans/2026-11-28-ballooning-policy-registration.md`, `...-result.md` | create | registration, result |

---

## Phase 1 — candidates, all inactive (agent work; nothing ships)

### Task 1: Text predicates

**Files:**
- Create: `app/pipeline/policy_classes.py`
- Test: `tests/test_policy_classes.py`

- [ ] **Step 1: Write the failing tests**

```python
"""The never/always-balloon classes the client named in feedback round 1
(docs/superpowers/specs/2026-11-28-ballooning-policy-design.md). Each
predicate errs toward NOT matching: a firing drops a balloon, a miss only
leaves the balloon the client already deletes by hand."""
import pytest

from app.pipeline import policy_classes as pc


@pytest.mark.parametrize("raw", ["(12,5)", "( 40,2 )", "(12)", "(1,5x45°)"])
def test_bracketed_reads_are_reference_dimensions(raw):
    assert pc.is_bracketed(raw)


@pytest.mark.parametrize("raw", ["R5 (2x)", "12,5", "(A)", "(SIEHE NOTE)",
                                 "(1) (2)", ""])
def test_a_dimension_that_merely_carries_parentheses_is_not_bracketed(raw):
    # "R5 (2x)" is a real radius with a count; "(A)" holds no number; "(1) (2)"
    # is two groups, not one reference value.
    assert not pc.is_bracketed(raw)


@pytest.mark.parametrize("raw", ["4x", "2 x", "4X", "3×", "x4", " 12x "])
def test_a_bare_count_is_a_multiplier(raw):
    assert pc.is_count_multiplier(raw)


@pytest.mark.parametrize("raw", ["4x R2,5", "4", "4x45°", "M4x0,7", "1234x", ""])
def test_a_dimension_carrying_a_count_is_not_a_multiplier(raw):
    # "4x R2,5" is the radius the count belongs to: it is the balloon to KEEP.
    assert not pc.is_count_multiplier(raw)


@pytest.mark.parametrize("raw", ["B", "c", "(B)", "△C", "A-A", "B – B", "Ä"])
def test_letters_and_section_labels_are_single_letter_marks(raw):
    assert pc.is_single_letter(raw)


@pytest.mark.parametrize("raw", ["A1", "M6", "R1", "AB", "A-B", "0,1 A", ""])
def test_anything_with_a_digit_or_two_different_letters_is_not(raw):
    # M6 is a thread and R1 a radius; "0,1 A" is a GD&T value with a datum.
    assert not pc.is_single_letter(raw)


@pytest.mark.parametrize("raw", ["201, 202, 203, 204", "201; 202", "5 6 7",
                                 "201,  202"])
def test_lists_of_integers_are_note_number_lists(raw):
    assert pc.is_number_list(raw)


@pytest.mark.parametrize("raw", ["10,2", "201", "0,125", "201,202", "1, 2 mm",
                                 "Note 1, 2", ""])
def test_a_decimal_or_a_single_number_is_not_a_list(raw):
    # "201,202" without a space reads as a decimal: refuse rather than guess.
    assert not pc.is_number_list(raw)


@pytest.mark.parametrize("raw", ["1.4301", "S235JR", "DC01", "EN AW-6082",
                                 "AlMg3", "X5CrNi18-10", "verzinkt",
                                 "pulverbeschichtet RAL 9005", "eloxiert",
                                 "Gewicht: 0,45 kg", "120 g", "Werkstoff"])
def test_material_coating_and_weight_are_material_core(raw):
    assert pc.is_material_core(raw)


@pytest.mark.parametrize("raw", ["B", "3", "20 ±0,1", "Ra 1,6", "", "ISO 2768-mK"])
def test_other_material_table_cells_are_not(raw):
    assert not pc.is_material_core(raw)
```

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_policy_classes.py -q -p no:cacheprovider`
Expected: FAIL / collection error, `ModuleNotFoundError: app.pipeline.policy_classes`.

- [ ] **Step 3: Implement**

```python
"""Text classes the client never (or always) balloons -- feedback round 1,
sub-project B1 (docs/superpowers/specs/2026-11-28-ballooning-policy-design.md).

Pure predicates over a raw read, with no Characteristic and no pipeline
import, so the policy rules and the eval diagnostic call the SAME functions.
Each errs toward NOT matching: a predicate that fires sends a balloon to the
tray, while a class it misses only leaves the balloon the client already
deletes by hand today."""
import re

_DIGIT = re.compile(r"\d")
_COUNT = re.compile(r"^(?:\d{1,3}\s*[xX×]|[xX×]\s*\d{1,3})$")
_LETTER = r"[A-Za-zÄÖÜäöü]"
# One letter (a revision index, a view name), or a section label "A-A".
_SINGLE = re.compile(rf"^(?:{_LETTER}|({_LETTER})\s*[-–]\s*\1)$")
# Surrounding marks a revision index is drawn in: parentheses, a triangle.
_DECOR = "()[]△▲▽∆ \t"
# Items separated by ";", by whitespace, or by a comma FOLLOWED by
# whitespace -- "201,202" is a decimal as far as anyone can tell.
_LIST = re.compile(r"^\d{1,4}(?:(?:\s*;\s*|,\s+|\s+)\d{1,4})+$")

# Material designations: Werkstoff numbers, EN steel / aluminium / copper
# names, common plastics. Checked only on rows the detector already called
# `material`, so a stray match costs a review flag, never a drop.
_MATERIAL = re.compile(
    r"\b(?:1\.\d{4}|S\d{3}[A-Z0-9]*|DC0\d|DX5\d[A-Z]*|C\d{2}E?|"
    r"X\d+[A-Z][A-Za-z0-9-]*|EN\s?AW|Al(?:Mg|Si|Zn|Cu)\w*|CuZn\w*|"
    r"PA\s?\d+|POM|PTFE|PE-?HD|Werkstoff|Material)\b", re.IGNORECASE)
_COATING = re.compile(
    r"verzink|beschicht|eloxi|lackier|pulver|galvani|chromat|vernickel|"
    r"brüniert|RAL\s?\d{4}|coating|anodi[sz]|powder", re.IGNORECASE)
_WEIGHT = re.compile(r"\d\s?(?:kg|g)\b|\bGewicht\b|\bMasse\b|\bweight\b",
                     re.IGNORECASE)


def is_bracketed(raw: str) -> bool:
    """A reference (Klammermaß) read: ONE parenthesised group holding a
    number is the whole read. "R5 (2x)" is a real radius with a count."""
    t = (raw or "").strip()
    return (t.startswith("(") and t.endswith(")")
            and t.count("(") == 1 and t.count(")") == 1
            and bool(_DIGIT.search(t)))


def is_count_multiplier(raw: str) -> bool:
    """A bare count ("4x") detected on its own. It belongs to the dimension
    beside it; "4x R2,5" read whole IS that dimension and must not match."""
    return bool(_COUNT.match((raw or "").strip()))


def is_single_letter(raw: str) -> bool:
    """A revision index or a view label: one letter, or "A-A", optionally
    drawn in parentheses or a triangle. Any digit disqualifies (M6, R1)."""
    t = (raw or "").strip(_DECOR)
    return bool(t) and not _DIGIT.search(t) and bool(_SINGLE.match(t))


def is_number_list(raw: str) -> bool:
    """Two or more integers and nothing else: boxed note references
    ("201, 202, 203") that point at the notes block."""
    return bool(_LIST.match((raw or "").strip()))


def is_material_core(raw: str) -> bool:
    """Material, coating or weight -- what the client balloons from a
    material table or title block "99% of the time"; nothing else there."""
    t = raw or ""
    return bool(_MATERIAL.search(t) or _COATING.search(t) or _WEIGHT.search(t))
```

- [ ] **Step 4: Run to verify it passes**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_policy_classes.py -q -p no:cacheprovider`
Expected: all pass. If a parametrised case fails, fix the PATTERN (the cases are the spec), and say which in the commit body.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/policy_classes.py tests/test_policy_classes.py
```
```bash
git commit -m "Recognise the classes the client never balloons, as pure text predicates" -m "Feedback round 1 named bracketed dimensions, bare counts, revision
letters, section labels and note-number lists as never ballooned, and
material/coating/weight as always ballooned. Pure predicates so the policy
rules and the eval diagnostic share one definition.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 2: Candidate rules (inactive)

**Files:**
- Modify: `app/pipeline/policy_rules.py` (imports at top; `FLAG_RULES`, `FLAG_REASONS`, `DROP_RULES`; new block after `_verifier_below`)
- Test: `tests/test_policy_rules.py` (append)

- [ ] **Step 1: Write the failing tests** (append to `tests/test_policy_rules.py`; `_c` is the file's existing helper)

```python
# ---- B1 ballooning-policy candidates (2026-11-28) -------------------------

def _drops(name, c, chars=None):
    return pr.DROP_RULES[name](c, chars or [c])


def test_policy_class_drops_fire_on_their_class_flagged_or_not():
    """Never-balloon classes leave the list whether or not a flag is set:
    nondim_kind flags every gdt/theoretical/note row, so an unflagged-only
    rule would never fire on four of these (spec §3.2)."""
    for flagged in (False, True):
        kw = dict(needs_review=flagged)
        assert _drops("reference_dim", _c(kind="dimension", raw_text="(12,5)", **kw))
        assert _drops("reference_dim", _c(kind="dimension", char_type="Reference",
                                          raw_text="12,5", **kw))
        assert _drops("count_multiplier", _c(kind="dimension", raw_text="4x", **kw))
        assert _drops("gdt_no_zone", _c(kind="gdt", raw_text="A", upper_tol="", **kw))
        assert _drops("single_letter", _c(kind="theoretical", raw_text="B", **kw))
        assert _drops("single_letter", _c(kind="material", raw_text="B", **kw))
        assert _drops("note_number_list", _c(kind="note", raw_text="201, 202", **kw))
        assert _drops("dimension_no_value", _c(kind="dimension", raw_text="A-A",
                                               nominal="", **kw))


def test_policy_class_drops_spare_the_dimension_beside_them():
    assert not _drops("reference_dim", _c(kind="dimension", raw_text="R5 (2x)"))
    assert not _drops("reference_dim", _c(kind="note", raw_text="(12)"))
    assert not _drops("count_multiplier", _c(kind="dimension", raw_text="4x R2,5"))
    assert not _drops("gdt_no_zone", _c(kind="gdt", raw_text="⏥ 0,05",
                                        upper_tol="0,05"))
    assert not _drops("single_letter", _c(kind="dimension", raw_text="B"))
    assert not _drops("single_letter", _c(kind="note", raw_text="M6"))
    assert not _drops("note_number_list", _c(kind="dimension", raw_text="5 6"))
    assert not _drops("dimension_no_value", _c(kind="dimension", raw_text="20",
                                               nominal="20"))


def test_material_core_flags_only_material_coating_and_weight():
    assert pr.FLAG_RULES["material_core"](_c(kind="material", raw_text="S235JR"))
    assert pr.FLAG_RULES["material_core"](_c(kind="material", raw_text="0,45 kg"))
    assert not pr.FLAG_RULES["material_core"](_c(kind="material", raw_text="B"))
    assert not pr.FLAG_RULES["material_core"](_c(kind="note", raw_text="verzinkt"))


def test_a_flagged_material_row_is_out_of_material_kinds_reach():
    """The material split needs no change to material_kind: it drops only
    UNFLAGGED rows, so flagging the core rows first keeps them for review."""
    row = _c(kind="material", raw_text="S235JR", confidence=1.0)
    row.needs_review = bool(pr.apply_flag_rules(row, ("material_core",)))
    assert row.needs_review
    assert pr.apply_drop_rules([row], ("material_kind",)) == [row]


def test_every_policy_class_drop_has_a_reviewer_reason_and_nothing_else_does():
    assert set(pr.DROP_REASONS) == set(pr.POLICY_CLASS_DROPS)
    assert set(pr.POLICY_CLASS_DROPS) <= set(pr.DROP_RULES)
    assert all(r and "rule:" not in r for r in pr.DROP_REASONS.values())


def test_drop_reasons_name_only_the_rules_that_fired():
    row = _c(kind="dimension", raw_text="(12,5)", nominal="12,5")
    assert pr.drop_reasons(row, [row], ("reference_dim", "count_multiplier",
                                        "conf_below_099")) == \
        [pr.DROP_REASONS["reference_dim"]]


def test_the_candidates_are_not_active():
    active = set(pr.active_drop_rules()) | set(pr.ACTIVE_FLAG_RULES)
    assert not active & (set(pr.POLICY_CLASS_DROPS) - {"theoretical_no_nominal"})
    assert "material_core" not in active
```

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_policy_rules.py -q -p no:cacheprovider`
Expected: the new tests FAIL with `KeyError: 'reference_dim'` / `AttributeError: ... DROP_REASONS`; the existing ones pass.

- [ ] **Step 3: Implement**

At the imports, add:

```python
from app.pipeline import policy_classes as _cls
```

After `_limit_filled`, add the flag rule:

```python
def _material_core(c):
    # The client balloons material, coating and weight "99% of the time"
    # (feedback round 1) and nothing else from a material table. Flagging
    # these rows keeps them out of material_kind's reach (it drops only
    # unflagged rows) and in front of a reviewer, never shipped silently.
    return c.kind == "material" and _cls.is_material_core(c.raw_text or "")
```

Add `"material_core": _material_core,` to `FLAG_RULES` and to `FLAG_REASONS`:

```python
    "material_core": "material / coating / weight — the client balloons "
                     "these; check the value",
```

After the verifier block (before `DROP_RULES`), add:

```python
# --- policy classes (2026-11-28, docs/superpowers/specs/2026-11-28-ballooning-policy-design.md)
# Classes the client said they never balloon. Unlike the phantom drops these
# fire on FLAGGED rows too: a never-balloon class is a balloon the client must
# delete either way, and nondim_kind flags every gdt/theoretical/note row.

def _reference_dim(c, chars):
    # Gold showed the parser's Reference path catching none of the client's
    # crossed bracketed dimensions, so the raw read is checked as well.
    return c.kind == "dimension" and (c.char_type == "Reference"
                                      or _cls.is_bracketed(c.raw_text or ""))


def _count_multiplier(c, chars):
    return c.kind == "dimension" and _cls.is_count_multiplier(c.raw_text or "")


def _gdt_no_zone(c, chars):
    # A frame with no value read: revision-index triangles came back as
    # Flatness 0 with an empty zone.
    return c.kind == "gdt" and not c.upper_tol


def _single_letter(c, chars):
    return c.kind in ("theoretical", "note", "material") \
        and _cls.is_single_letter(c.raw_text or "")


def _note_number_list(c, chars):
    return c.kind == "note" and _cls.is_number_list(c.raw_text or "")


def _dimension_no_value(c, chars):
    # A section label read as a dimension parses to no nominal at all.
    return c.kind == "dimension" and not c.nominal
```

Add to `DROP_RULES`:

```python
    "reference_dim": _reference_dim,
    "count_multiplier": _count_multiplier,
    "gdt_no_zone": _gdt_no_zone,
    "single_letter": _single_letter,
    "note_number_list": _note_number_list,
    "dimension_no_value": _dimension_no_value,
```

After `DROP_RULES`, add:

```python
# The B1 candidates, priced by app/eval/class_check.py. theoretical_no_nominal
# failed on precision in 2026-09-25 under a keep rule that charged every
# matched drop; it is re-priced under B1's (policy-excluded is not charged).
POLICY_CLASS_DROPS: Tuple[str, ...] = (
    "reference_dim", "count_multiplier", "gdt_no_zone",
    "theoretical_no_nominal", "single_letter", "note_number_list",
    "dimension_no_value")

# A tray row reaches the reviewer with its reasons as a tooltip; a policy
# class says WHY it is not ballooned, where the phantom drops' generic
# "low confidence" would be false (these rows are often read at 0.99+).
DROP_REASONS: Dict[str, str] = {
    "reference_dim": "bracketed (reference) dimension — not ballooned by "
                     "default; confirm to add",
    "count_multiplier": "count (e.g. 4x) — belongs to the dimension beside "
                        "it; confirm to add",
    "gdt_no_zone": "GD&T frame with no value read — often a revision "
                   "marker; confirm to add",
    "theoretical_no_nominal": "boxed callout with no value — often a "
                              "revision marker; confirm to add",
    "single_letter": "single letter — revision marker or view label; "
                     "confirm to add",
    "note_number_list": "note numbers — they point to the notes, not "
                        "ballooned; confirm to add",
    "dimension_no_value": "no value read — often a view label; confirm to add",
}


def drop_reasons(c: Characteristic, chars: Sequence[Characteristic],
                 names: Sequence[str]) -> List[str]:
    """The reviewer reasons of the named rules that drop `c` from `chars`
    (the list that stage saw), for rules that have one."""
    return [DROP_REASONS[n] for n in names
            if n in DROP_REASONS and DROP_RULES[n](c, chars)]
```

- [ ] **Step 4: Run to verify it passes**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_policy_rules.py tests/test_policy_classes.py -q -p no:cacheprovider`
Expected: all pass, including the existing `FLAG_REASONS` 1:1 test.

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/policy_rules.py tests/test_policy_rules.py
```
```bash
git commit -m "Add the ballooning-policy candidates as inactive rules" -m "Seven drop candidates for the never-balloon classes and a material_core
flag that keeps material/coating/weight in review. None is active: each
is priced by score --class-check before it may ship.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 3: Tray reasons and a flag-rules seam

**Files:**
- Modify: `app/pipeline/extract.py:256-286` (`_policy_with_suggestions`, `_apply_active_policy`)
- Modify: `app/eval/reapply.py:52` (`reapply_current_code`)
- Test: `tests/test_extract_policy.py` (append)

- [ ] **Step 1: Write the failing tests**

```python
# ---- B1: tray reasons and the flag-rules seam (2026-11-28) ----------------
from app.models import Characteristic
from app.pipeline import policy_rules as _pr
from app.pipeline.extract import SUGGESTION_REASON, _policy_with_suggestions


def _row(pos, **kw):
    base = dict(pos=pos, target_region=(pos * 100, 0, pos * 100 + 50, 20),
                confidence=0.995, kind="dimension")
    base.update(kw)
    return Characteristic(**base)


def test_a_policy_class_drop_reaches_the_tray_with_its_own_reason():
    rows = [_row(1, raw_text="20", nominal="20", upper_tol="0,1", lower_tol="-0,1"),
            _row(2, raw_text="(12,5)", nominal="12,5", char_type="Reference")]
    stages = (("contained_duplicate",), (), ("reference_dim",))
    kept, sugg = _policy_with_suggestions(rows, stages, flag_rules=())
    assert [c.raw_text for c in kept] == ["20"]
    assert sugg[0].suggested and sugg[0].pos == 0
    assert sugg[0].review_reasons[-1] == _pr.DROP_REASONS["reference_dim"]
    assert SUGGESTION_REASON not in sugg[0].review_reasons


def test_a_phantom_drop_keeps_the_generic_tray_reason():
    rows = [_row(1, raw_text="20", nominal="20", upper_tol="0,1",
                 lower_tol="-0,1", confidence=0.9)]
    _, sugg = _policy_with_suggestions(rows, (("contained_duplicate",),
                                              ("conf_below_099",)), flag_rules=())
    assert sugg[0].review_reasons[-1] == SUGGESTION_REASON


def test_flag_rules_can_be_named_so_a_flag_candidate_can_be_priced():
    row = _row(1, kind="material", raw_text="S235JR", confidence=0.9)
    stages = (("contained_duplicate",), ("material_kind",))
    kept, sugg = _policy_with_suggestions([row], stages,
                                          flag_rules=("material_core",))
    assert kept == [row] and not sugg and row.needs_review
    row2 = _row(1, kind="material", raw_text="S235JR", confidence=0.9)
    kept, sugg = _policy_with_suggestions([row2], stages, flag_rules=())
    assert not kept and sugg == [row2]
```

Also append to `tests/eval/test_reapply.py` (create the import if absent):

```python
def test_reapply_takes_named_flag_rules():
    """class_check prices material_core by re-running the post-read policy
    with the flag added; the default stays ACTIVE_FLAG_RULES."""
    import inspect
    from app.eval.reapply import reapply_current_code
    assert inspect.signature(reapply_current_code).parameters["flag_rules"].default is None
```

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_extract_policy.py tests/eval/test_reapply.py -q -p no:cacheprovider`
Expected: new tests FAIL with `TypeError: ... unexpected keyword argument 'flag_rules'` / `KeyError: 'flag_rules'`.

- [ ] **Step 3: Implement** — replace `_policy_with_suggestions` in `app/pipeline/extract.py`:

```python
def _policy_with_suggestions(results, drop_stages=None, flag_rules=None):
    """(kept, suggestions): the active policy, with rows dropped by stage 2 or
    later KEPT ASIDE for the reviewer instead of deleted
    (docs/plans/2026-10-07-suggestion-tray-design.md). Stage 1 removes
    duplicates of a balloon, which are not suggestions. Flags first, then the
    stages, exactly as _apply_active_policy has always run them.

    A tray row carries the reason of the rule that put it there when that
    rule has one (policy_rules.DROP_REASONS: the client's never-balloon
    classes), else the generic SUGGESTION_REASON. `flag_rules` defaults to
    the active ones; app/eval/class_check.py names its own to price a flag."""
    names = pr.ACTIVE_FLAG_RULES if flag_rules is None else flag_rules
    for c in results:
        extra = pr.apply_flag_rules(c, names)
        if extra:
            c.needs_review = True
            c.review_reasons = [*c.review_reasons, *extra]
    stages = pr.ACTIVE_DROP_STAGES if drop_stages is None else drop_stages
    kept, dropped = pr.split_drop_stages(results, stages)
    suggestions = []
    seen = results
    for k, (stage_names, rows) in enumerate(zip(stages, dropped)):
        if k >= 1:
            for c in rows:
                # Reasons judged on the list THIS stage saw, as it dropped.
                why = pr.drop_reasons(c, seen, stage_names) or [SUGGESTION_REASON]
                c.suggested = True
                c.pos = 0
                c.review_reasons = [*c.review_reasons, *why]
                suggestions.append(c)
        gone = {id(c) for c in rows}
        seen = [c for c in seen if id(c) not in gone]
    return kept, suggestions
```

Change `_apply_active_policy`'s signature and call to pass `flag_rules=None` through unchanged (`return _policy_with_suggestions(results, drop_stages)[0]` stays as is — it already uses the defaults).

In `app/eval/reapply.py`, change the signature and the non-fill call:

```python
def reapply_current_code(dump: PredictionDump, fill: bool = False,
                         drop_stages=None, conventions=None,
                         flag_rules=None) -> PredictionDump:
```
```python
    if not fill:
        kept, suggestions = _policy_with_suggestions(new_chars, stages,
                                                     flag_rules=flag_rules)
```

and add to its docstring: "`flag_rules` names the flag rules to apply; None keeps ACTIVE (class_check prices a flag candidate this way)."

- [ ] **Step 4: Run the policy, extract and reapply tests, then the tray UI parity tests**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_extract_policy.py tests/eval/test_reapply.py tests/test_policy_rules.py tests/review -q -p no:cacheprovider`
Expected: all pass. (No stage-2 rule has a `DROP_REASONS` entry, so every existing tray row keeps `SUGGESTION_REASON` — existing tray tests must pass untouched.)

- [ ] **Step 5: Commit**

```bash
git add app/pipeline/extract.py app/eval/reapply.py tests/test_extract_policy.py tests/eval/test_reapply.py
```
```bash
git commit -m "Give a tray row its rule's reason and let pricing name the flag rules" -m "A bracketed dimension read at 0.99 is not 'low confidence', so a policy
class tells the reviewer why it is not ballooned. The flag_rules seam lets
class_check price material_core through the real post-read policy.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 4: `class_check` digest

**Files:**
- Create: `app/eval/class_check.py`
- Test: `tests/eval/test_class_check.py`

- [ ] **Step 1: Write the failing tests**

```python
"""score --class-check prices each ballooning-policy candidate as a third
drop stage over a PINNED copy of the shipped policy, and splits the matched
rows it drops by what gold calls them (spec §3.4, §5)."""
import pytest

from app.eval import class_check as cc
from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights)
from app.models import Characteristic, ExtractionResult, RunConfig
from tests.eval.test_phantom_profile import RECT, SCALE, _box


def _setup(bracket_gold="Klammermaß"):
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT,
                   characteristics=[
        GoldCharacteristic(balloon=1, position_pt=(300, 300), char_type="Distance",
                           nominal="20", upper_tol="0,1", lower_tol="-0,1"),
        GoldCharacteristic(balloon=2, position_pt=(500, 300), char_type=bracket_gold,
                           nominal="28"),
    ])

    def c(pos, x, y, raw, kind="dimension", **kw):
        return Characteristic(pos=pos, kind=kind, raw_text=raw, confidence=0.995,
                              target_region=_box(x, y), **kw)
    chars = [c(1, 300, 300, "20 ±0,1"),      # correct, kept by every rule
             c(2, 500, 300, "(28)"),         # bracketed, matched to gold row 2
             c(3, 700, 700, "4x"),           # bare count, no gold: a phantom
             c(4, 800, 200, "S235JR", kind="material")]
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars))
    return {"D": dump}, {"D": gold}


def _report(**kw):
    dumps, golds = _setup(**kw.pop("setup", {}))
    return cc.class_report(dumps, golds, ["D"], ReviewCostWeights(),
                           MatchParams(), **kw)


def test_a_bracketed_row_gold_calls_a_reference_is_policy_excluded():
    d = _report(rules=["reference_dim"])["rules"]["reference_dim"]["dropped"]
    assert d["fired"] == 1 and d["policy_excluded"] == 1
    assert d["collateral_fully_correct_flagged"] + \
        d["collateral_fully_correct_unflagged"] + d["collateral_other"] == 0


def test_the_same_row_gold_calls_a_distance_is_collateral():
    d = _report(rules=["reference_dim"], setup={"bracket_gold": "Distance"}
                )["rules"]["reference_dim"]["dropped"]
    assert d["policy_excluded"] == 0
    assert d["collateral_other"] + d["collateral_fully_correct_flagged"] + \
        d["collateral_fully_correct_unflagged"] == 1


def test_a_bare_count_with_no_gold_is_a_false_detection():
    d = _report(rules=["count_multiplier"])["rules"]["count_multiplier"]["dropped"]
    assert d["fired"] == 1 and d["false_flagged"] + d["false_unflagged"] == 1


def test_the_buckets_partition_what_fired():
    for name, entry in _report()["rules"].items():
        if name in cc.CANDIDATE_FLAGS:
            continue
        d = entry["dropped"]
        assert d["fired"] == sum(v for k, v in d.items() if k != "fired"), name


def test_a_full_run_prices_every_arm_and_a_joint_one():
    r = _report()
    assert set(r["rules"]) == set(cc.POLICY_CLASS_DROPS) | set(cc.CANDIDATE_FLAGS)
    assert {"control", "joint"} <= set(r)
    assert all("after" in e and isinstance(e["passes"], bool)
               for e in r["rules"].values())


def test_the_diagnostic_shows_firings_and_shapes_but_no_price():
    r = _report(diagnostic_only=True)
    assert "control" not in r and "joint" not in r
    assert all("after" not in e and "passes" not in e for e in r["rules"].values())
    assert r["shapes"]["bracketed"]["all"] == 1
    assert r["shapes"]["count_multiplier"]["all"] == 1


def test_material_core_reports_what_it_returns_from_the_tray():
    e = _report(rules=["material_core"])["rules"]["material_core"]
    # In the control the unflagged material row goes to the tray (stage 2's
    # material_kind ignores confidence); flagged, it stays in the list.
    assert e["returned_from_tray"] == 1 and e["newly_flagged"] == 1


def test_an_unknown_rule_is_refused():
    with pytest.raises(ValueError):
        _report(rules=["conf_below_099"])


def test_the_keep_rule():
    c = {"delivered_precision": 0.8, "matched_precision": 0.9, "escaped": 5,
         "counts": {"false_detection": 10}}
    ok = {"delivered_precision": 0.82, "matched_precision": 0.9, "escaped": 5,
          "counts": {"false_detection": 8}}
    clean = {"collateral_fully_correct_flagged": 0,
             "collateral_fully_correct_unflagged": 1}
    assert cc.passes(c, ok, clean)
    assert not cc.passes(c, {**ok, "escaped": 6}, clean)
    assert not cc.passes(c, {**ok, "matched_precision": 0.89}, clean)
    assert not cc.passes(c, {**ok, "counts": {"false_detection": 10}}, clean)
    assert not cc.passes(c, ok, {**clean, "collateral_fully_correct_flagged": 1})
    assert not cc.passes(c, {**ok, "delivered_precision": None}, clean)
```

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_class_check.py -q -p no:cacheprovider`
Expected: collection error, `ModuleNotFoundError: app.eval.class_check`.

- [ ] **Step 3: Implement** `app/eval/class_check.py`:

```python
"""`score --class-check`: price the ballooning-policy candidates
(docs/superpowers/specs/2026-11-28-ballooning-policy-design.md §3.4, §5).

Control = the stored dumps through today's post-read code with the flags and
drop stages PINNED below -- the policy the candidates were registered
against, so a candidate that later ships is never priced against itself.
A drop arm = the control with the candidate applied as a THIRD stage to the
rows the control kept, then RE-SCORED, matching included. The flag arm
(material_core) re-runs the whole post-read policy with the flag added,
because a flag changes what stage 2 drops.

The matched rows an arm drops are split by the gold row they paired with:
POLICY-EXCLUDED when gold labels that row as the rule's own class -- the
client said never to balloon it, and gold, drawn from historical stamped
drawings, balloons it inconsistently -- and COLLATERAL otherwise. The
operator decided (2026-11-28) that the stated policy beats inconsistent
gold: policy-excluded drops are reported, not charged.

Counts only; never a value."""
from typing import Dict, Optional, Sequence

from app.eval.drop_check import _stats
from app.eval.models import GoldDoc, MatchParams, PredictionDump, ReviewCostWeights
from app.eval.normalize import canon_char_type
from app.eval.policy_check import _score_all
from app.eval.reapply import reapply_current_code
from app.pipeline import policy_classes as cls
from app.pipeline.policy_rules import (DROP_RULES, FLAG_RULES,
                                       POLICY_CLASS_DROPS, apply_drop_rules)

# Shipped when the candidates were registered (2026-11-28). Pinned, never read
# from ACTIVE_*: see the module docstring.
BASE_FLAGS = ("nondim_kind", "no_tolerance", "limit_filled")
BASE_STAGES = (("contained_duplicate",),
               ("conf_below_099", "material_kind", "tight_cluster"))
CANDIDATE_FLAGS = ("material_core",)
# Gold's own label for a rule's class, canonicalised (normalize.canon_char_type).
# The other classes have no gold label, so every matched drop is collateral.
POLICY_CLASS_GOLD = {"reference_dim": frozenset({"Reference"})}
# Registered: at most one fully-correct row (flagged or not) dropped outside
# the rule's class, per split.
COLLATERAL_BOUND = 1
SHAPES = {"bracketed": cls.is_bracketed,
          "count_multiplier": cls.is_count_multiplier,
          "single_letter": cls.is_single_letter,
          "number_list": cls.is_number_list,
          "material_core": cls.is_material_core}
_FULLY_CORRECT = ("correct", "flagged_correct")
_BUCKETS = ("false_flagged", "false_unflagged", "policy_excluded",
            "collateral_fully_correct_flagged",
            "collateral_fully_correct_unflagged", "collateral_other", "unscored")


def passes(control: Dict, arm: Dict, dropped: Dict) -> bool:
    """The registered keep rule for a drop (spec §5), minus the feedback
    clause, which is judged from feedback_class_check's own output.
    An unmeasured precision is never a pass."""
    for k in ("delivered_precision", "matched_precision"):
        if arm[k] is None or (control[k] is not None and arm[k] < control[k]):
            return False
    if arm["escaped"] > control["escaped"]:
        return False
    if arm["counts"].get("false_detection", 0) >= \
            control["counts"].get("false_detection", 0):
        return False
    return (dropped["collateral_fully_correct_flagged"]
            + dropped["collateral_fully_correct_unflagged"]) <= COLLATERAL_BOUND


def _control(dumps, doc_ids, flags=BASE_FLAGS):
    return {i: reapply_current_code(dumps[i], drop_stages=BASE_STAGES,
                                    flag_rules=flags) for i in doc_ids}


def _drop_arm(control, rules):
    """(arm dumps, {doc: rows dropped}). Rows are identified by object, not
    pos: tray rows all carry pos 0."""
    arm, dropped = {}, {}
    for i, d in control.items():
        a = d.model_copy(deep=True)
        rows = a.result.characteristics
        kept = apply_drop_rules(rows, rules)
        keep = {id(c) for c in kept}
        dropped[i] = [c for c in rows if id(c) not in keep]
        a.result.characteristics = kept
        a.result.suggestions = [*a.result.suggestions, *dropped[i]]
        arm[i] = a
    return arm, dropped


def _classify(rules, dropped, c_scores, golds, doc_ids) -> Dict[str, int]:
    own = frozenset().union(*(POLICY_CLASS_GOLD.get(r, frozenset())
                              for r in rules))
    hist = dict.fromkeys(_BUCKETS, 0)
    for doc_id, s in zip(doc_ids, c_scores):
        pairs = {p.pred_pos: p for p in s.pairs}
        false = set(s.false_positions)
        gold_type = {g.balloon: canon_char_type(g.char_type)
                     for g in golds[doc_id].characteristics}
        for c in dropped[doc_id]:
            p = pairs.get(c.pos) if c.pos else None
            if p is not None:
                if gold_type.get(p.gold_balloon) in own:
                    hist["policy_excluded"] += 1
                elif p.taxonomy in _FULLY_CORRECT:
                    hist["collateral_fully_correct_"
                         + ("flagged" if p.flagged else "unflagged")] += 1
                else:
                    hist["collateral_other"] += 1
            elif c.pos and c.pos in false:
                hist["false_" + ("flagged" if c.needs_review else "unflagged")] += 1
            else:
                # Regionless or pos-0 rows: scoring never saw them.
                hist["unscored"] += 1
    hist["fired"] = sum(len(v) for v in dropped.values())
    assert hist["fired"] == sum(hist[b] for b in _BUCKETS)
    return hist


def _shapes(control, c_scores, doc_ids) -> Dict[str, Dict[str, int]]:
    """How often each raw-text shape occurs at all -- the diagnostic that says
    whether a rule keyed on it can fire (spec §2: do the reads even keep the
    parentheses?)."""
    out = {n: {"all": 0, "matched": 0, "false": 0, "tray": 0} for n in SHAPES}
    for doc_id, s in zip(doc_ids, c_scores):
        matched = {p.pred_pos for p in s.pairs}
        false = set(s.false_positions)
        d = control[doc_id].result
        rows = [(c, False) for c in d.characteristics] + \
            [(c, True) for c in d.suggestions]
        for c, in_tray in rows:
            for name, f in SHAPES.items():
                if not f(c.raw_text or ""):
                    continue
                o = out[name]
                o["all"] += 1
                if in_tray:
                    o["tray"] += 1
                elif c.pos in matched:
                    o["matched"] += 1
                elif c.pos in false:
                    o["false"] += 1
    return out


def _flag_entry(dumps, control, doc_ids, golds, weights, params, c_stats,
                name, diagnostic_only) -> Dict:
    arm = _control(dumps, doc_ids, flags=BASE_FLAGS + (name,))
    entry = {
        "newly_flagged": sum(1 for i in doc_ids
                             for c in arm[i].result.characteristics
                             if FLAG_RULES[name](c)),
        "returned_from_tray": sum(len(control[i].result.suggestions)
                                  - len(arm[i].result.suggestions)
                                  for i in doc_ids),
    }
    if not diagnostic_only:
        a_stats = _stats(_score_all(arm, golds, doc_ids, weights, params),
                         len(doc_ids))
        entry["after"] = a_stats
        # A flag cannot ship a new value unchecked: precision and silent
        # errors must hold; the false-detection clause does not apply.
        entry["passes"] = (a_stats["escaped"] <= c_stats["escaped"]
                           and a_stats["delivered_precision"] is not None
                           and (c_stats["delivered_precision"] is None
                                or a_stats["delivered_precision"]
                                >= c_stats["delivered_precision"]))
    return entry


def class_report(dumps: Dict[str, PredictionDump], golds: Dict[str, GoldDoc],
                 doc_ids: Sequence[str], weights: ReviewCostWeights,
                 params: MatchParams, rules: Optional[Sequence[str]] = None,
                 diagnostic_only: bool = False) -> Dict:
    known = (*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS)
    names = list(rules) if rules is not None else list(known)
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"unknown class rule(s): {unknown}; known: {list(known)}")
    if not doc_ids:
        raise ValueError("class_report: doc_ids is empty -- nothing to price")
    assert all(n in DROP_RULES for n in POLICY_CLASS_DROPS)

    n = len(doc_ids)
    control = _control(dumps, doc_ids)
    c_scores = _score_all(control, golds, doc_ids, weights, params)
    c_stats = _stats(c_scores, n)
    out: Dict = {"n_docs": n, "base_flags": list(BASE_FLAGS),
                 "base_stages": [list(s) for s in BASE_STAGES],
                 "diagnostic_only": diagnostic_only,
                 "shapes": _shapes(control, c_scores, doc_ids), "rules": {}}
    if not diagnostic_only:
        out["control"] = c_stats

    def drop_entry(rs):
        arm, dropped = _drop_arm(control, rs)
        entry = {"dropped": _classify(rs, dropped, c_scores, golds, doc_ids)}
        if not diagnostic_only:
            a_stats = _stats(_score_all(arm, golds, doc_ids, weights, params), n)
            entry["after"] = a_stats
            entry["passes"] = passes(c_stats, a_stats, entry["dropped"])
        return entry

    for name in names:
        out["rules"][name] = (
            _flag_entry(dumps, control, doc_ids, golds, weights, params,
                        c_stats, name, diagnostic_only)
            if name in CANDIDATE_FLAGS else drop_entry((name,)))
    drops = tuple(nm for nm in names if nm in POLICY_CLASS_DROPS)
    if not diagnostic_only and len(drops) > 1:
        out["joint"] = {"rules": list(drops), **drop_entry(drops)}
    return out
```

- [ ] **Step 4: Run to verify it passes**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_class_check.py tests/eval/test_drop_check.py -q -p no:cacheprovider`
Expected: all pass. If `test_a_bracketed_row_gold_calls_a_reference_is_policy_excluded` fails because the fixture row did not match, print `s.pairs` in a scratch test, fix the FIXTURE geometry (not the code), and note it in the commit.

- [ ] **Step 5: Commit**

```bash
git add app/eval/class_check.py tests/eval/test_class_check.py
```
```bash
git commit -m "Price the ballooning-policy candidates against a pinned policy" -m "score --class-check applies each candidate as a third stage and splits the
matched rows it drops into policy-excluded (gold calls them the rule's own
class) and collateral, so the client's stated policy can beat inconsistent
gold without hiding real damage.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 5: Runner flags

**Files:**
- Modify: `app/eval/runner.py` (`_SCORE_DIGEST_FLAGS`/`_SCORE_DIGEST_NEEDS` ~line 717; the name checks near the `--drop-check` validation ~line 940; the digest writers after the `drop_configs` block ~line 1186; argparse after `--drop-out` ~line 1497; the score defaults tuple ~line 693)
- Modify: `tests/eval/test_runner_output_hardening.py` (`CLASS_A`, the parametrize list at ~line 517), `tests/eval/test_runner_output_exploits.py` (`FLAGS`, docstring table)
- Test: `tests/eval/test_runner_class_check.py`

- [ ] **Step 1: Write the failing tests**

```python
"""score --class-check writes counts to a file and leaves the scored report
byte-identical; --class-rules restricts it to the rules selected on train,
which is all dev and test may price."""
import json

from tests.eval.test_runner_phantom_profile import _score, _write


def test_class_check_writes_counts_and_keeps_the_report(tmp_path):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir) == 0
    plain = (tmp_path / "r.report.json").read_text()
    out = tmp_path / "class.json"
    assert _score(tmp_path, run, gold_dir, "--class-check",
                  "--class-out", str(out)) == 0
    assert (tmp_path / "r.report.json").read_text() == plain
    r = json.loads(out.read_text())
    assert r["kind"] == "class-check-digest" and "control" in r


def test_the_diagnostic_carries_no_price(tmp_path):
    run, gold_dir = _write(tmp_path)
    out = tmp_path / "class.json"
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-diagnostic",
                  "--class-out", str(out)) == 0
    assert "control" not in json.loads(out.read_text())


def test_class_rules_restricts_the_priced_set(tmp_path):
    run, gold_dir = _write(tmp_path)
    out = tmp_path / "class.json"
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-rules",
                  "reference_dim", "--class-out", str(out)) == 0
    assert list(json.loads(out.read_text())["rules"]) == ["reference_dim"]


def test_an_unknown_class_rule_fails_before_scoring(tmp_path):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-rules",
                  "conf_below_099") == 1
    assert not (tmp_path / "r.report.json").exists()
```

In `tests/eval/test_runner_output_hardening.py`, add to `CLASS_A`:

```python
    "class-out": (lambda t, r, o: _score_argv(t, r, "phantom", "--class-check",
                                              "--class-out", str(o)),
                  "class-check-digest"),
```

and add `("--class-out", "--class-check")` to the parametrize list of `test_a_digest_flag_without_its_check_is_refused`.

In `tests/eval/test_runner_output_exploits.py`, add after the `score--drop-out` entry in `FLAGS`:

```python
    Flag("score--class-out", "score", "--class-out", "A", _a("class-out"),
         suffix=".json", bad_suffix=".txt"),
```

and the docstring row `| \`score --class-out\` | class-check digest | A | yes |` after the drop-out row.

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_runner_class_check.py tests/eval/test_runner_output_hardening.py tests/eval/test_runner_output_exploits.py -q -p no:cacheprovider`
Expected: new tests FAIL (`unrecognized arguments: --class-check`).

- [ ] **Step 3: Implement** in `app/eval/runner.py`:

1. Append `("class_out", "class-check-digest")` to `_SCORE_DIGEST_FLAGS` and `("--class-out", "class_check", "--class-check")` to `_SCORE_DIGEST_NEEDS`.
2. Add `("class_check", False),` next to `("drop_check", False)` in the score defaults tuple.
3. After the `--drop-check` name validation block, add:

```python
    class_rules = None
    if getattr(args, "class_check", False):
        from app.eval.class_check import CANDIDATE_FLAGS
        from app.pipeline.policy_rules import POLICY_CLASS_DROPS
        known = (*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS)
        class_rules = ([n for n in args.class_rules.split(",") if n]
                       if args.class_rules else list(known))
        unknown = [n for n in class_rules if n not in known]
        if unknown:
            # Checked before scoring, like --drop-configs.
            print(f"ERROR: unknown class rule(s) {unknown}; known: "
                  f"{list(known)}", file=sys.stderr)
            return 1
```

4. After the `drop_configs` digest block, add:

```python
    # The ballooning-policy candidates (2026-11-28): control and arms built
    # from the ORIGINAL dumps through a PINNED post-read policy, so
    # --reapply-policy alongside cannot apply today's code twice.
    if class_rules is not None:
        from app.eval.class_check import class_report
        cr = class_report(original_dumps, gold, doc_ids, weights, params,
                          rules=class_rules,
                          diagnostic_only=args.class_diagnostic)
        if "class_out" in digest_targets:
            write_json_digest(digest_targets["class_out"],
                              "class-check-digest", cr)
        print(f"class-check: {len(cr['rules'])} rule(s) "
              f"diagnostic_only={cr['diagnostic_only']}")
```

5. argparse, after `--drop-out`:

```python
    p.add_argument("--class-check", action="store_true",
                   help="DIAGNOSTIC: price the ballooning-policy candidates "
                        "(never-balloon classes, material_core) as a third "
                        "drop stage over a pinned policy; counts only")
    p.add_argument("--class-rules", default="",
                   help="comma-separated candidates to price (default: all). "
                        "Dev and test price ONLY those selected on train")
    p.add_argument("--class-diagnostic", action="store_true",
                   help="with --class-check: firings and raw-text shapes "
                        "only, no price -- run BEFORE registering predictions")
    p.add_argument("--class-out", default=None,
                   help="write the --class-check JSON here (counts only)")
```

- [ ] **Step 4: Run to verify it passes**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval -q -p no:cacheprovider`
Expected: all pass, including the exploit completeness test.

- [ ] **Step 5: Commit**

```bash
git add app/eval/runner.py tests/eval/test_runner_class_check.py tests/eval/test_runner_output_hardening.py tests/eval/test_runner_output_exploits.py
```
```bash
git commit -m "Wire score --class-check, with a price-free diagnostic mode" -m "The diagnostic shows which candidates can fire at all, so predictions are
registered before any price is seen. --class-out is a Class A digest with
its own kind marker and probe.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 6: Join rules to the feedback drawings

**Files:**
- Create: `app/eval/feedback_class.py`
- Test: `tests/eval/test_feedback_class.py`

The client's balloon numbers are `export_share.refresh_rows`'s numbering of the exported rows. This module takes those rows (built by the operator CLI in Task 7), the reader's `marks.json` and `table.md` for the same part, and counts per rule. If the rows do not reproduce the exported table, the part is `measured: false`: a join that cannot be checked is never a pass.

- [ ] **Step 1: Write the failing tests**

```python
"""Join rule firings on the exported rows to the positions the client
crossed out (spec §3.4). Synthetic marks and tables only."""
from app.eval import feedback_class as fc
from app.models import Characteristic

TABLE = """# Feedback X

| Pos | Merkmal | Nennmaß | O-TOL | U-TOL | yellow | Excel G | PDF verdict | PDF remark(s) | method |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Distance | 20 | 0,1 | -0,1 |  |  |  |  |  |
| 2 | Distance | 4 |  |  | Y |  | discard |  | cross |
| 3 | Distance | 12,5 |  |  |  |  |  |  | arrow |
"""
MARKS = {"kind": "feedback-marks", "links": [
    {"id": "l1", "balloon_pos": [2], "method": "cross", "verdict": "discard"},
    {"id": "l2", "balloon_pos": [3], "method": "arrow", "verdict": None},
]}


def _rows():
    def c(pos, raw, nominal):
        return Characteristic(pos=pos, kind="dimension", raw_text=raw,
                              nominal=nominal, target_region=(0, 0, 1, 1))
    return [c(1, "20 ±0,1", "20"), c(2, "4x", "4"), c(3, "(12,5)", "12,5")]


def test_table_rows_reads_pos_and_nominal():
    assert fc.table_rows(TABLE) == {1: "20", 2: "4", 3: "12,5"}


def test_a_crossed_count_is_a_hit_and_an_uncrossed_bracket_a_misfire():
    r = fc.part_counts(_rows(), MARKS, fc.table_rows(TABLE),
                       ["count_multiplier", "reference_dim"])
    assert r["measured"]
    assert r["rules"]["count_multiplier"] == {"fired": 1, "hit_crossed": 1,
                                              "hit_other_discard": 0, "misfire": 0}
    # Pos 3 carries a remark but no discard verdict: firing there misfires.
    assert r["rules"]["reference_dim"]["misfire"] == 1


def test_rows_that_do_not_reproduce_the_export_are_not_measured():
    rows = _rows()
    rows[0].nominal = "21"
    r = fc.part_counts(rows, MARKS, fc.table_rows(TABLE), ["count_multiplier"])
    assert r == {"measured": False, "mismatch": 1}


def test_a_missing_row_is_a_mismatch():
    r = fc.part_counts(_rows()[:2], MARKS, fc.table_rows(TABLE), ["reference_dim"])
    assert r == {"measured": False, "mismatch": 1}
```

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_feedback_class.py -q -p no:cacheprovider`
Expected: `ModuleNotFoundError: app.eval.feedback_class`.

- [ ] **Step 3: Implement** `app/eval/feedback_class.py`:

```python
"""Count, per candidate rule, how its firings on an exported drawing line up
with the positions the client crossed out in feedback round 1 (spec §3.4).

Pure: the operator CLI (feedback_class_check.py) rebuilds the exported rows
from a dump and the drawing, and reads the feedback reader's own outputs.
Counts only. A part whose rows do not reproduce the exported table is
`measured: false` -- a join that cannot be checked is never evidence."""
import re
from typing import Dict, List, Sequence, Set, Tuple

from app.models import Characteristic
from app.pipeline.policy_rules import DROP_RULES, FLAG_RULES

_ROW = re.compile(r"^\|\s*(\d+)\s*\|")


def table_rows(md: str) -> Dict[int, str]:
    """{pos: Nennmaß} from the reader's table.md (columns: Pos, Merkmal,
    Nennmaß, ...)."""
    out = {}
    for line in md.splitlines():
        if _ROW.match(line):
            cells = [x.strip() for x in line.strip().strip("|").split("|")]
            out[int(cells[0])] = cells[2]
    return out


def crossed_positions(marks: Dict) -> Tuple[Set[int], Set[int]]:
    """(crossed out by a cross, discarded by any mark)."""
    crossed, discarded = set(), set()
    for link in marks.get("links", []):
        if link.get("verdict") != "discard":
            continue
        pos = set(link.get("balloon_pos") or [])
        discarded |= pos
        if "cross" in (link.get("method") or ""):
            crossed |= pos
    return crossed, discarded


def _fires(name: str, c: Characteristic, rows: List[Characteristic]) -> bool:
    return FLAG_RULES[name](c) if name in FLAG_RULES else DROP_RULES[name](c, rows)


def part_counts(rows: List[Characteristic], marks: Dict, table: Dict[int, str],
                names: Sequence[str]) -> Dict:
    exported = {c.pos: (c.nominal or "").strip() for c in rows}
    mismatch = sum(1 for p in set(exported) | set(table)
                   if exported.get(p) != table.get(p))
    if mismatch:
        return {"measured": False, "mismatch": mismatch}
    crossed, discarded = crossed_positions(marks)
    out = {"measured": True, "n_rows": len(rows), "n_crossed": len(crossed),
           "n_discarded": len(discarded), "rules": {}}
    for name in names:
        fired = {c.pos for c in rows if _fires(name, c, rows)}
        out["rules"][name] = {
            "fired": len(fired),
            "hit_crossed": len(fired & crossed),
            "hit_other_discard": len((fired & discarded) - crossed),
            "misfire": len(fired - discarded),
        }
    return out
```

- [ ] **Step 4: Run to verify it passes**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/eval/test_feedback_class.py -q -p no:cacheprovider`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add app/eval/feedback_class.py tests/eval/test_feedback_class.py
```
```bash
git commit -m "Join candidate rules to the client's crossed-out balloons" -m "Four feedback drawings are the only client-labelled check of what each
class rule removes. A part whose rebuilt rows do not reproduce the
exported table is not measured rather than trusted.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 7: Operator CLI `feedback_class_check.py`

**Files:**
- Create: `feedback_class_check.py` (repo root, next to `read_feedback.py` and `export_share.py`)
- Test: `tests/test_feedback_class_check_cli.py`

- [ ] **Step 1: Write the failing test**

```python
"""The CLI opens client drawings, so an agent session is refused before any
argument is read (second line behind the Bash guard, as read_feedback.py)."""
import feedback_class_check as cli


def test_an_agent_session_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli.main(["--manifest", "/nonexistent"]) == 2
    assert "operator tool" in capsys.readouterr().err


def test_the_default_output_is_git_ignored_feedback_out():
    assert cli.DEFAULT_OUT.parts[-2:] == ("out", "class-check.json")
    assert "feedback" in cli.DEFAULT_OUT.parts
```

- [ ] **Step 2: Run to verify it fails**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_feedback_class_check_cli.py -q -p no:cacheprovider`
Expected: `ModuleNotFoundError: feedback_class_check`.

- [ ] **Step 3: Implement** `feedback_class_check.py`:

```python
"""Count, per ballooning-policy candidate, hits on the balloons the client
crossed out in feedback round 1 (docs/superpowers/specs/2026-11-28-ballooning-policy-design.md §3.4).

Operator tool: it renders client drawings to rebuild the exported numbering,
so it is NOT in the agent allowlist. Run it from your own terminal:

    python feedback_class_check.py --manifest ~/client-share-manifest.json

For each part with a feedback/out/<part>.marks.json, finds <run>/<part> plus
the dump suffix in the manifest's run dirs, rebuilds the exported rows with
export_share.refresh_rows (the same function the export used), and writes
counts to feedback/out/class-check.json (git-ignored). The terminal gets
counts only. Exit 0 every part measured, 1 a part skipped or not measured,
2 refused."""
import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
DEFAULT_OUT = REPO / "feedback" / "out" / "class-check.json"
_PRED = ".pred.json"
_DRAWING = ".p" + "df"   # kept out of command strings the guard scans


def _client_root():
    from read_feedback import _client_root as root
    return root()


def main(argv=None) -> int:
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True,
                    help="share_select manifest: {runs: [{run, hashes}]}")
    ap.add_argument("--runs", default=None, help="default: <client root>/runs")
    ap.add_argument("--originals", default=None,
                    help="default: <client root>/corpus/originals")
    ap.add_argument("--marks", default=str(REPO / "feedback" / "out"))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    a = ap.parse_args(argv)

    from app.eval.dump import load_dump
    from app.eval.feedback_class import part_counts, table_rows
    from app.eval.class_check import CANDIDATE_FLAGS
    from app.pipeline.policy_rules import POLICY_CLASS_DROPS
    from export_share import refresh_rows

    root = None if (a.runs and a.originals) else Path(_client_root())
    runs_root = Path(a.runs) if a.runs else root / "runs"
    originals = Path(a.originals) if a.originals else root / "corpus" / "originals"
    run_dirs = [runs_root / r["run"] for r in
                json.loads(Path(a.manifest).read_text(encoding="utf-8"))["runs"]]
    names = [*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS]

    result, bad = {"kind": "feedback-class-check", "parts": {}}, 0
    for marks_path in sorted(Path(a.marks).glob("*.marks.json")):
        part = marks_path.name[:-len(".marks.json")]
        dump_path = next((d / f"{part}{_PRED}" for d in run_dirs
                          if (d / f"{part}{_PRED}").is_file()), None)
        drawing = originals / f"{part}{_DRAWING}"
        if dump_path is None or not drawing.is_file():
            print(f"SKIP {part}: missing {'dump' if dump_path is None else 'drawing'}",
                  file=sys.stderr)
            bad += 1
            continue
        dump = load_dump(dump_path)
        rows = [c for c in dump.result.characteristics if not c.suggested]
        rows, _ = refresh_rows(rows, drawing,
                               dump.result.render_scale or dump.scale)
        table = table_rows((Path(a.marks) / f"{part}.table.md").read_text(encoding="utf-8"))
        counts = part_counts(rows, json.loads(marks_path.read_text(encoding="utf-8")),
                             table, names)
        result["parts"][part] = counts
        if not counts["measured"]:
            bad += 1
            print(f"{part}: NOT MEASURED, {counts['mismatch']} row(s) differ "
                  f"from the export")
            continue
        fired = {n: v["fired"] for n, v in counts["rules"].items() if v["fired"]}
        print(f"{part}: rows={counts['n_rows']} crossed={counts['n_crossed']} "
              f"fired={fired}")
    Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"wrote {a.out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run to verify it passes**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_feedback_class_check_cli.py -q -p no:cacheprovider`
Expected: pass. Also confirm `_client_root` exists in `read_feedback.py` (it does at the time of writing, line ~33); if it was renamed, import the new name.

- [ ] **Step 5: Commit**

```bash
git add feedback_class_check.py tests/test_feedback_class_check_cli.py
```
```bash
git commit -m "Add the operator CLI that checks candidates against the feedback drawings" -m "It rebuilds the exported numbering with export_share.refresh_rows, so a
rule's firings join to the client's crossed balloons by the same pos the
client saw. Refuses an agent session; writes counts to git-ignored
feedback/out.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 8: Full suite, review, merge Phase 1

- [ ] **Step 1:** Run the full suite (command in the ground rules). Expected: 0 failures beyond the two environmental `test_title_block.py` ones in a worktree.
- [ ] **Step 2:** Whole-branch review (`superpowers:code-reviewer`): spec §3 compliance, every new test fails on the parent commit, no client value in any committed file, candidates inactive (`test_the_candidates_are_not_active`).
- [ ] **Step 3:** Local `--no-ff` merge to `main` after the suite passes on the merged result (`superpowers:finishing-a-development-branch`). Behaviour of the shipped product is unchanged at this point except the tray tooltip seam, which no active rule uses.

---

## Phase 2 — diagnostic, registration, pricing (operator runs, agent writes)

### Task 9: Diagnostic script and registration

**Files:**
- Create (git-ignored, never committed): `feedback/b1/diagnostic.sh` in the MAIN repo
- Create: `docs/plans/2026-11-28-ballooning-policy-registration.md`

**Which dumps (batch-B review, 2026-11-28):** price on `r3-trainpredict`, `r4-control` and `r4-controltest`, NOT the r5 runs. r5 was predicted with stage 2 active before the suggestion tray existed, so its stage-2 drops, every unflagged material row included, were DELETED from the dumps, and `material_core` could never return a row there (the digest marks that `not_measured`). `class_check` reapplies the pinned stage 2 itself, and reapplying stage 2 to r4 reproduced r5 exactly (2026-10-06).

- [ ] **Step 1: Write `feedback/b1/diagnostic.sh`** (with the Write tool; the operator runs it from the repo root in their own terminal: `bash feedback/b1/diagnostic.sh`):

```bash
#!/usr/bin/env bash
# B1 diagnostic: which candidates can fire at all. Counts-only outputs land
# in docs/eval/; the operator runs this, never the agent.
set -euo pipefail
ROOT="${SINDRI_CLIENT_ROOT:-$HOME/sindri-client-data}"
SCOPE=(--max-pages 1 --dpi 300 --exclude-clamped --splits "$ROOT/meta/splits.json" --weights docs/eval/weights.json --gold "$ROOT/gold" --pdfs "$ROOT/corpus/originals")
for spec in train:r3-trainpredict dev:r4-control test:r4-controltest; do
  split="${spec%%:*}"; run="${spec#*:}"
  python3 -m app.eval.runner score --run "$ROOT/runs/$run" --split "$split" "${SCOPE[@]}" \
    --name "b1-diag-$split" --out "$ROOT/reports/b1-diag-$split.report.json" \
    --class-check --class-diagnostic --class-out "docs/eval/b1-diag-$split.json"
done
python3 feedback_class_check.py --manifest "$HOME/client-share-manifest.json"
echo "done: docs/eval/b1-diag-{train,dev,test}.json and feedback/out/class-check.json"
```

Tell the operator: run it in a plain terminal; if a `b1-diag-*.json` already exists without its kind marker, delete it first (CLAUDE.md §2, H1).

- [ ] **Step 2: Read the outputs** (`docs/eval/b1-diag-*.json`, `feedback/out/class-check.json`). Report per rule and split: `fired`, buckets; `shapes` (does `bracketed` / `count_multiplier` occur in reads at all?); feedback hits/misfires, and any `measured: false` part. If a part is not measured, stop and ask the operator before going on.

- [ ] **Step 3: Drop dead candidates.** A drop candidate with `fired == 0` on train is not registered (spec §5.1). Record each one and why in the registration.

- [ ] **Step 4: Write the registration** `docs/plans/2026-11-28-ballooning-policy-registration.md`: per surviving rule, the mechanism it assumes, predicted counts on train/dev/test (false detections removed, policy-excluded, collateral fully correct, escaped_error change, delivered/matched precision direction), and the binding keep rule copied from spec §5, including the feedback clause (≥ 1 crossed hit, 0 misfires; `not_measured` needs an operator decision) and "no weightings clause, no cost clause". `material_core`: predicted `returned_from_tray`, `newly_flagged`; keep iff `passes` (escaped and delivered precision hold). Name the damage counter per rule and show it moved in the diagnostic (`collateral_*` > 0 somewhere, or say it could not and why that is acceptable).

- [ ] **Step 5: Commit the registration and the diagnostic digests together**

```bash
git add docs/plans/2026-11-28-ballooning-policy-registration.md docs/eval/b1-diag-train.json docs/eval/b1-diag-dev.json docs/eval/b1-diag-test.json
```
```bash
git commit -m "Register predictions for the ballooning-policy candidates" -m "Written after the price-free diagnostic and before any price is seen.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 10: Pricing and result

**Files:**
- Create (git-ignored): `feedback/b1/price-train.sh`, `feedback/b1/price-devtest.sh`
- Create: `docs/plans/2026-11-28-ballooning-policy-result.md`

- [ ] **Step 1: Train.** `feedback/b1/price-train.sh` = the diagnostic loop body for `train:r3-trainpredict` only, without `--class-diagnostic`, with `--class-rules <registered survivors, comma-separated>`, names `b1-class-train`, `--class-out docs/eval/b1-class-train.json`. Operator runs it. Read the digest: per rule `passes`, and the feedback clause from Task 9's `class-check.json`. The SELECTED set = rules passing every clause on train.
- [ ] **Step 2: Dev and test.** `feedback/b1/price-devtest.sh` = the same for `dev:r4-control` and `test:r4-controltest` with `--class-rules <selected set>` only. Operator runs it. A rule is KEPT iff it passes on dev and test too.
- [ ] **Step 3: Write the result doc** (prediction vs measured per rule and split, the joint arm, policy-excluded vs collateral, feedback hits, decision). Counts only. If nothing is kept, the result doc says so, `EXPERIMENTS.md` gets the entry, and Task 11 is skipped.
- [ ] **Step 4: Commit** the result doc and `docs/eval/b1-class-*.json` (`git add` each path, then `git commit -m "Price the ballooning-policy candidates (DERIVED)"` with the trailer).

---

## Phase 3 — ship the kept rules (agent work, after Task 10 keeps at least one)

### Task 11: Stage 3, the reference setting, docs

**Files:**
- Modify: `app/pipeline/policy_rules.py` (`ACTIVE_DROP_STAGES`, `ACTIVE_FLAG_RULES`, new `active_drop_stages()`, `keep_reference()`)
- Modify: `app/pipeline/extract.py:267`, `app/eval/reapply.py:86`, `app/review/header.py:37` (read `pr.active_drop_stages()` instead of `pr.ACTIVE_DROP_STAGES`)
- Modify: `app/batch/runtime.py` (`Runtime.from_env`: validate the setting at boot)
- Modify: `docs/deploy/vps.md` (setting table)
- Test: `tests/test_policy_rules.py`, `tests/test_extract_policy.py`, the runtime boot test file that already covers `SINDRI_BALLOON_*` (`grep -rln "SINDRI_BALLOON_RADIUS_PT" tests/`)

If `reference_dim` was NOT kept, skip every step that mentions the setting (YAGNI); the rest stands.

**Check before activating (batch-A review):** stage-3 tray rows can be FLAGGED (stage 2 only ever dropped unflagged rows). Read how `app/review/grading.py`'s `suggestion_*` grades, `table.js`'s "Low confidence" filter label and `opConfirmSuggestions`, and the progress counts treat a suggested row with `needs_review=True`. Add a test for each place that must not count it as an open flag, and rename the filter's label if "Low confidence" is now false for its rows.

- [ ] **Step 1: Write the failing tests**

```python
def test_kept_policy_classes_are_the_third_stage():
    # KEPT = the set Task 10 kept, in POLICY_CLASS_DROPS order.
    KEPT = tuple(n for n in pr.POLICY_CLASS_DROPS if n in pr.ACTIVE_DROP_STAGES[2])
    assert pr.ACTIVE_DROP_STAGES[:2] == (("contained_duplicate",),
                                         ("conf_below_099", "material_kind",
                                          "tight_cluster"))
    assert KEPT and pr.ACTIVE_DROP_STAGES[2] == KEPT


def test_the_reference_setting_keeps_bracketed_dimensions(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_REFERENCE", "1")
    assert "reference_dim" not in pr.active_drop_rules()
    monkeypatch.setenv("SINDRI_BALLOON_REFERENCE", "0")
    assert "reference_dim" in pr.active_drop_rules()
    monkeypatch.delenv("SINDRI_BALLOON_REFERENCE")
    assert "reference_dim" in pr.active_drop_rules()


def test_an_invalid_reference_setting_refuses(monkeypatch):
    import pytest
    monkeypatch.setenv("SINDRI_BALLOON_REFERENCE", "yes")
    with pytest.raises(pr.PolicySettingError):
        pr.active_drop_stages()
```

In `tests/test_extract_policy.py`:

```python
def test_with_the_setting_a_bracketed_row_ships(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_REFERENCE", "1")
    row = _row(1, raw_text="(12,5)", nominal="12,5", char_type="Reference")
    kept, sugg = _policy_with_suggestions([row])
    assert kept == [row] and not sugg
```

In the runtime boot test file, mirror its existing invalid-balloon-setting test with `SINDRI_BALLOON_REFERENCE=yes` and assert the boot raises `PolicySettingError`.

If `material_core` was kept, also add `assert "material_core" in pr.ACTIVE_FLAG_RULES` and a `review.py` RunConfig test that `flag_rules` records it.

- [ ] **Step 2: Run to verify they fail**

Run: `/home/clemi/mci/sindri/.venv/bin/python -m pytest tests/test_policy_rules.py tests/test_extract_policy.py -q -p no:cacheprovider`
Expected: FAIL (`IndexError` on `ACTIVE_DROP_STAGES[2]`, `AttributeError: PolicySettingError`).

- [ ] **Step 3: Implement** in `policy_rules.py` (add `import os`):

```python
ACTIVE_DROP_STAGES: Tuple[Tuple[str, ...], ...] = (
    ("contained_duplicate",),
    ("conf_below_099", "material_kind", "tight_cluster"),
    # Stage 3 (kept 2026-11-28, docs/plans/2026-11-28-ballooning-policy-result.md):
    # the client's never-balloon classes, to the tray with their own reasons.
    (<the kept rules, in POLICY_CLASS_DROPS order>),
)

REFERENCE_SETTING = "SINDRI_BALLOON_REFERENCE"


class PolicySettingError(ValueError):
    pass


def keep_reference() -> bool:
    """SINDRI_BALLOON_REFERENCE=1: the client wants bracketed (reference)
    dimensions ballooned, so reference_dim leaves stage 3. Read per call, so
    a test's monkeypatched environment applies; validated at boot."""
    raw = (os.environ.get(REFERENCE_SETTING) or "").strip()
    if raw in ("", "0"):
        return False
    if raw == "1":
        return True
    raise PolicySettingError(f"{REFERENCE_SETTING} must be 0 or 1")


def active_drop_stages() -> Tuple[Tuple[str, ...], ...]:
    """ACTIVE_DROP_STAGES under the deployment's settings. Stage positions
    are kept (an emptied stage stays, empty), because stage index 1+ is what
    sends a row to the tray."""
    if not keep_reference():
        return ACTIVE_DROP_STAGES
    return tuple(tuple(n for n in s if n != "reference_dim")
                 for s in ACTIVE_DROP_STAGES)
```

Change `active_drop_rules()` to flatten `active_drop_stages()`. Replace `pr.ACTIVE_DROP_STAGES` with `pr.active_drop_stages()` at `extract.py:267`, `reapply.py:86` and `header.py:37`. In `Runtime.from_env`, next to `_balloon_settings()`:

```python
        # Same for the ballooning policy setting (policy_rules.keep_reference).
        _policy_rules.keep_reference()
```

with `from app.pipeline import policy_rules as _policy_rules` at the top. Add `material_core` to `ACTIVE_FLAG_RULES` if kept, with a comment citing the result doc. In `docs/deploy/vps.md`, after the balloon style table, add a "Ballooning policy" subsection: `SINDRI_BALLOON_REFERENCE` | 0 | `1` balloons bracketed (reference) dimensions instead of offering them in the tray; invalid values refuse the boot.

- [ ] **Step 4: Run the full suite.** Expected: 0 failures. Tests that pinned two stages (grep `ACTIVE_DROP_STAGES` in `tests/`) are updated in this commit, each with a one-line reason.

- [ ] **Step 5: Commit** (`git add` the touched paths, then `git commit -m "Ship the kept ballooning-policy rules as drop stage 3"` with a body citing the result doc and the trailer).

### Task 12: Derived confirmation, logs, merge

- [ ] **Step 1:** `feedback/b1/confirm.sh` (git-ignored): for dev and test, `score --reapply-policy` on `r5-control` / `r5-controltest` with the scope flags, names `b1-reapply-{dev,test}`, then `runner summary ... --out docs/eval/b1-reapply-{dev,test}-summary.json` and `runner compare <root>/reports/limitflag-reapply-{dev,test}.report.json <root>/reports/b1-reapply-{dev,test}.report.json --out docs/eval/b1-reapply-{dev,test}-vs-limitflag.json`. If a `limitflag-reapply-*` report name does not exist, the `docs/eval/limitflag-reapply-*-summary.json` digests name the report; never `ls` the root. Operator runs it.
- [ ] **Step 2:** Check the reapplied deltas equal the joint arm's in `b1-class-{dev,test}.json` on every shared count (the pinned base equals today's code before stage 3, so they must). A mismatch stops the task: the pricing and the shipped code have drifted.
- [ ] **Step 3:** Append the result doc's §"Shipped" with the confirmed numbers; `EXPERIMENTS.md` entry (Config / Result / Decision / Revisit if, tagged DERIVED); a short CLAUDE.md §2 paragraph: stage 3 shipped (which rules), the setting, `class_check` pins its base, every dump predicted from now on differs in `drop_rules` from the r5 controls. Commit docs + digests.
- [ ] **Step 4:** Whole-branch review, full suite on the merged result, local `--no-ff` merge to `main`. Remind the operator to push.

---

## Self-review notes

- Spec coverage: §3.1 → Task 1; §3.2 rules/flag/stage-3/`DROP_REASONS` → Tasks 2, 3, 11; §3.3 setting → Task 11; §3.4 diagnostic → Tasks 4, 5; feedback check → Tasks 6, 7; §4 data flow → Tasks 3, 11; §5 pricing/keep rule → Tasks 4 (`passes`), 9, 10, 12; §6 testing → every task; §7 order → phases; §8 risks → Task 9 step 3 (dead candidates), registration.
- Names used consistently: `POLICY_CLASS_DROPS`, `DROP_REASONS`, `drop_reasons()`, `CANDIDATE_FLAGS`, `BASE_FLAGS`, `BASE_STAGES`, `class_report(rules=, diagnostic_only=)`, `passes(control, arm, dropped)`, `part_counts(rows, marks, table, names)`, `active_drop_stages()`, `keep_reference()`, `PolicySettingError`.
- The keep rule's feedback clause is judged in Task 10 from `class-check.json`, not inside `class_check.passes`, because the two run on different inputs.
