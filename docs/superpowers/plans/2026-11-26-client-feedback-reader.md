# Client Feedback Reader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the client's red markup on our exported ballooned PDFs into a per-balloon table (joined with the client's Excel remarks) that an agent can debug from.

**Architecture:** A new package `app/feedback/` reads one page into typed primitives (red remark text, our blue balloons, red annotations), links them by deterministic geometry rules, joins the result with the feedback workbook and writes `<part>.marks.json` + `<part>.table.md`. An operator-only repo-root script `read_feedback.py` drives it. Spec: `docs/superpowers/specs/2026-11-26-client-feedback-reader-design.md`.

**Tech Stack:** Python 3, PyMuPDF (`fitz` 1.24), openpyxl 3.1, pytest.

---

## Ground rules for whoever executes this

* **CLAUDE.md §1 applies.** Never run a command whose string contains `.pdf` or
  `.xlsx` (the Bash guard denies it, synthetic files included). Tests create
  such files inside `tmp_path`; that is fine because the *command* is just
  `python -m pytest ...`. Never open anything under `feedback/` or the
  protected root yourself; the operator runs `read_feedback.py`.
* `CLAUDECODE` is set in an agent shell. `read_feedback.main` refuses when it is
  set, so every CLI test `monkeypatch.delenv("CLAUDECODE", raising=False)`s.
* `app/feedback` must not import `app.pipeline` or `app.eval` (a test enforces
  it). Tests may import `app.pipeline.ballooned_pdf` to draw real balloons.
* Run tests with `.venv/bin/python -m pytest tests/feedback -q`.
* Commits: imperative subject, body says why, trailer
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. One task, one commit.

## File structure

| File | Responsibility |
|---|---|
| `app/feedback/__init__.py` | package docstring only |
| `app/feedback/geom.py` | rect/point/segment helpers (PDF points) |
| `app/feedback/model.py` | dataclasses `Comment`, `Balloon`, `Mark`, `Cross`, `Link`, `PageMarks` |
| `app/feedback/extract.py` | page → `PageMarks` (spans, balloons, annotations); no rules |
| `app/feedback/crosses.py` | marks → crosses + remaining marks |
| `app/feedback/link.py` | `PageMarks` → `LinkResult` (rules 2-7) |
| `app/feedback/sheet.py` | feedback workbook → `{pos: SheetRow}` |
| `app/feedback/report.py` | checks, marks JSON, markdown table, thresholds |
| `read_feedback.py` | operator CLI: pairing, writing, counts-only print |
| `tests/feedback/__init__.py` | empty |
| `tests/feedback/conftest.py` | `PageBuilder` (real balloons + red markup), `make_sheet` |
| `tests/feedback/test_hygiene.py` | gitignore + import boundary |
| `tests/feedback/test_geom.py`, `test_extract.py`, `test_crosses.py`, `test_link.py`, `test_sheet.py`, `test_report.py`, `test_cli.py` | unit tests per module |
| `.gitignore` | add `feedback/` |
| `docs/eval/DATA-HANDLING.md` | new section on the feedback exception |

---

### Task 0 (OPERATOR): move the feedback PDFs into the protected root

Agents cannot do this step. The operator runs, in their own terminal:

```bash
mkdir -p ~/sindri-client-data/feedback
mv feedback/pdf ~/sindri-client-data/feedback/pdf
```

The workbooks stay in the repo's `feedback/`. Nothing to commit.

---

### Task 1: ignore `feedback/` explicitly and fence the package

`feedback/` only looks ignored today because `*.xlsx`/`*.pdf` are; the
tool's `feedback/out/*.md` and `*.json` would be committable.

**Files:**
- Create: `app/feedback/__init__.py`, `tests/feedback/__init__.py`, `tests/feedback/test_hygiene.py`
- Modify: `.gitignore`

- [ ] **Step 1: Write the failing tests**

`tests/feedback/__init__.py`: empty file.

`app/feedback/__init__.py`:

```python
"""Read the client's marked-up feedback on our exported drawings.

Analysis tooling, not product and not the scoring harness: it never imports
app.pipeline or app.eval. Operator-run through read_feedback.py, because it
opens client drawings (CLAUDE.md §1).
"""
```

`tests/feedback/test_hygiene.py`:

```python
"""The feedback tool writes client remark text into feedback/out; none of it
may ever be committable, and the package must stay outside the product and
harness import graphs."""
import ast
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _git_ignored(rel):
    r = subprocess.run(["git", "check-ignore", "-q", rel], cwd=REPO)
    if r.returncode == 128:
        pytest.skip("not a git checkout")
    return r.returncode == 0


@pytest.mark.parametrize("rel", ["feedback/out/p.table.md", "feedback/out/p.marks.json",
                                 "feedback/notes.txt"])
def test_everything_under_feedback_is_git_ignored(rel):
    # *.xlsx / *.pdf patterns alone left the tool's markdown and JSON output
    # committable; the whole directory must be ignored.
    assert _git_ignored(rel)


def test_feedback_package_imports_neither_pipeline_nor_eval():
    pkg = REPO / "app" / "feedback"
    for py in pkg.glob("*.py"):
        tree = ast.parse(py.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not n.startswith(("app.pipeline", "app.eval")), f"{py.name} imports {n}"
```

- [ ] **Step 2: Run, expect FAIL**

Run: `.venv/bin/python -m pytest tests/feedback/test_hygiene.py -q`
Expected: the three `test_everything_under_feedback_is_git_ignored` cases FAIL; the boundary test passes.

- [ ] **Step 3: Add the ignore rule**

Append to `.gitignore`, right after the `export/` line. Anchor it with a leading slash: a bare `feedback/` also ignores app/feedback and tests/feedback.

```gitignore

# Client feedback round (operator-shared workbooks + read_feedback.py output).
# Holds client remark text; see docs/eval/DATA-HANDLING.md "Client feedback".
/feedback/
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback/test_hygiene.py -q`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add .gitignore app/feedback/__init__.py tests/feedback/__init__.py tests/feedback/test_hygiene.py
git commit -m "Ignore feedback/ explicitly and fence the feedback package

The feedback reader writes client remark text to feedback/out as markdown
and JSON, which the *.xlsx/*.pdf patterns did not cover.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: geometry helpers and the data model

**Files:**
- Create: `app/feedback/geom.py`, `app/feedback/model.py`, `tests/feedback/test_geom.py`

- [ ] **Step 1: Write the failing tests**

`tests/feedback/test_geom.py`:

```python
from app.feedback.geom import (centre, contains, in_ellipse, inflate, point_rect_dist,
                               rect_rect_dist, segment_params, union)


def test_inflate_and_contains():
    r = inflate((10, 10, 20, 20), 2)
    assert r == (8, 8, 22, 22)
    assert contains(r, (8, 22)) and not contains(r, (7.9, 15))


def test_point_rect_dist_is_zero_inside_and_euclidean_outside():
    assert point_rect_dist((15, 15), (10, 10, 20, 20)) == 0
    assert point_rect_dist((23, 24), (10, 10, 20, 20)) == 5.0


def test_rect_rect_dist():
    assert rect_rect_dist((0, 0, 10, 10), (5, 5, 20, 20)) == 0
    assert rect_rect_dist((0, 0, 10, 10), (13, 14, 20, 20)) == 5.0


def test_ellipse_excludes_the_bbox_corner():
    r = (0, 0, 20, 10)
    assert in_ellipse(r, (10, 5)) and not in_ellipse(r, (1, 1))


def test_segment_params_finds_the_crossing_and_none_when_parallel():
    t, u = segment_params((0, 0), (10, 10), (0, 10), (10, 0))
    assert abs(t - 0.5) < 1e-9 and abs(u - 0.5) < 1e-9
    assert segment_params((0, 0), (10, 0), (0, 5), (10, 5)) is None


def test_centre_and_union():
    assert centre((0, 0, 10, 20)) == (5, 10)
    assert union([(0, 0, 1, 1), (5, -2, 6, 3)]) == (0, -2, 6, 3)
```

- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError: app.feedback.geom`)

Run: `.venv/bin/python -m pytest tests/feedback/test_geom.py -q`

- [ ] **Step 3: Implement**

`app/feedback/geom.py`:

```python
"""Plane geometry in PDF points. Rects are (x0, y0, x1, y1), points (x, y)."""
from math import hypot


def inflate(r, d):
    return (r[0] - d, r[1] - d, r[2] + d, r[3] + d)


def contains(r, p):
    return r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3]


def in_ellipse(r, p):
    """Inside the ellipse inscribed in r -- a Circle annotation's real outline,
    so a balloon in the corner of its bbox is not 'circled'."""
    rx, ry = (r[2] - r[0]) / 2.0, (r[3] - r[1]) / 2.0
    if rx <= 0 or ry <= 0:
        return False
    cx, cy = r[0] + rx, r[1] + ry
    return ((p[0] - cx) / rx) ** 2 + ((p[1] - cy) / ry) ** 2 <= 1.0


def point_rect_dist(p, r):
    dx = max(r[0] - p[0], 0.0, p[0] - r[2])
    dy = max(r[1] - p[1], 0.0, p[1] - r[3])
    return hypot(dx, dy)


def rect_rect_dist(a, b):
    dx = max(b[0] - a[2], 0.0, a[0] - b[2])
    dy = max(b[1] - a[3], 0.0, a[1] - b[3])
    return hypot(dx, dy)


def centre(r):
    return ((r[0] + r[2]) / 2.0, (r[1] + r[3]) / 2.0)


def union(rects):
    rects = list(rects)
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


def segment_params(p1, p2, q1, q2):
    """(t, u) with p1 + t(p2-p1) == q1 + u(q2-q1), or None for parallel lines.
    Both in [0, 1] means the segments cross."""
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    sx, sy = q2[0] - q1[0], q2[1] - q1[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-9:
        return None
    qx, qy = q1[0] - p1[0], q1[1] - p1[1]
    return (qx * sy - qy * sx) / den, (qx * ry - qy * rx) / den
```

`app/feedback/model.py`:

```python
"""Typed primitives of one feedback page and the links between them.

All coordinates are PDF points in page space. Tuples, not fitz objects, so
everything serialises with dataclasses.asdict.
"""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

Pt = Tuple[float, float]
Rect = Tuple[float, float, float, float]


@dataclass
class Comment:
    """One remark: red text spans merged into a block."""
    id: str
    text: str
    bbox: Rect
    n_spans: int = 1


@dataclass
class Balloon:
    """One of OUR balloons (blue number + circle + optional leader)."""
    pos: int
    centre: Pt
    radius: float
    leader_end: Optional[Pt] = None


@dataclass
class Mark:
    """One red annotation. arrow: points = [tail, head]; line: [a, b];
    ink: all stroke points flattened, strokes kept separately."""
    id: str
    kind: str                      # arrow | line | rect | circle | ink
    points: List[Pt]
    rect: Rect
    strokes: List[List[Pt]] = field(default_factory=list)


@dataclass
class Cross:
    id: str
    mark_ids: List[str]
    rect: Rect


@dataclass
class Link:
    id: str
    comment_id: Optional[str]
    mark_ids: List[str]
    balloon_pos: List[int]
    method: str        # cross|arrow|leader|nearest_unique|ambiguous|no_remark|nearest_balloon|unanchored
    verdict: str = ""  # discard | ignore_region | ""
    ambiguous: bool = False
    candidates: List[str] = field(default_factory=list)
    region: Optional[Rect] = None


@dataclass
class PageMarks:
    comments: List[Comment] = field(default_factory=list)
    balloons: List[Balloon] = field(default_factory=list)
    marks: List[Mark] = field(default_factory=list)
    unused_annots: List[str] = field(default_factory=list)
    n_red_spans: int = 0
    n_annots: int = 0
    rotation: int = 0
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add app/feedback/geom.py app/feedback/model.py tests/feedback/test_geom.py
git commit -m "Add geometry helpers and the feedback data model

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: test page builder, and remark extraction

**Files:**
- Create: `tests/feedback/conftest.py`, `tests/feedback/test_extract.py`, `app/feedback/extract.py`

- [ ] **Step 1: Write the builder and failing tests**

`tests/feedback/conftest.py`:

```python
"""Synthetic feedback pages: OUR balloons drawn by the real exporter, then the
client's red markup added as annotations and red text, saved and reopened so
tests read the serialised form exactly like a returned file."""
import fitz
import openpyxl
import pytest
from openpyxl.styles import PatternFill

from app.models import Characteristic
from app.pipeline.ballooned_pdf import render_ballooned_pdf

RED = (1, 0, 0)
S = 300 / 72.0  # render_ballooned_pdf takes image-space pixels at 300 dpi


class PageBuilder:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self._balloons = []
        self._ops = []
        self._doc = None

    def balloon(self, pos, centre, box):
        """centre and box in PDF points."""
        self._balloons.append((pos, centre, box))
        return self

    def text(self, xy, s, color=RED, size=9):
        self._ops.append(("text", xy, s, color, size))
        return self

    def line(self, a, b, start_head=False, end_head=False, color=RED):
        self._ops.append(("line", a, b, start_head, end_head, color))
        return self

    def arrow(self, tail, head):
        return self.line(tail, head, end_head=True)

    def rect(self, r, color=RED):
        self._ops.append(("rect", r, color))
        return self

    def circle(self, r):
        self._ops.append(("circle", r))
        return self

    def ink(self, strokes):
        self._ops.append(("ink", strokes))
        return self

    def save(self, path):
        src = self.tmp / "src.pdf"
        d = fitz.open()
        d.new_page(width=800, height=600)
        d.save(src)
        d.close()
        rows = [Characteristic(pos=p, balloon_xy=(c[0] * S, c[1] * S),
                               target_region=tuple(v * S for v in box))
                for p, c, box in self._balloons]
        ballooned = self.tmp / "ballooned.pdf"
        render_ballooned_pdf(src, rows, out_path=ballooned)
        doc = fitz.open(ballooned)
        page = doc[0]
        for op in self._ops:
            kind = op[0]
            if kind == "text":
                _, xy, s, color, size = op
                page.insert_text(xy, s, fontsize=size, color=color)
            elif kind == "line":
                _, a, b, sh, eh, color = op
                an = page.add_line_annot(a, b)
                an.set_line_ends(fitz.PDF_ANNOT_LE_OPEN_ARROW if sh else fitz.PDF_ANNOT_LE_NONE,
                                 fitz.PDF_ANNOT_LE_OPEN_ARROW if eh else fitz.PDF_ANNOT_LE_NONE)
                an.set_colors(stroke=color)
                an.update()
            elif kind == "rect":
                an = page.add_rect_annot(fitz.Rect(op[1]))
                an.set_colors(stroke=op[2])
                an.update()
            elif kind == "circle":
                an = page.add_circle_annot(fitz.Rect(op[1]))
                an.set_colors(stroke=RED)
                an.update()
            elif kind == "ink":
                an = page.add_ink_annot(op[1])
                an.set_colors(stroke=RED)
                an.update()
        doc.save(path)
        doc.close()
        return path

    def build(self):
        """The marked-up page, reopened from disk."""
        path = self.save(self.tmp / "feedback.pdf")
        self._doc = fitz.open(path)
        return self._doc[0]


@pytest.fixture
def page_builder(tmp_path):
    return PageBuilder(tmp_path)


YELLOW = PatternFill(fill_type="solid", fgColor="FFFFFF00")


def make_sheet(path, rows):
    """rows: (pos, char_type, nominal, upper, lower, yellow, remark).
    Same shape as our export: two header rows, data from row 3, G = remark."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inspection"
    ws.append(["Pos.", "Merkmal", "Nennmaß", "O-TOL", "U-TOL"])
    ws.append(["Pos.", "Characteristic", "Nominal value", "Upper-tol", "Lower-tol"])
    for pos, ct, nom, up, lo, yellow, remark in rows:
        ws.append([pos, ct, nom, up, lo, None, remark])
        if yellow:
            for col in range(1, 8):
                ws.cell(row=ws.max_row, column=col).fill = YELLOW
    wb.save(path)
    return path
```

`tests/feedback/test_extract.py`:

```python
from app.feedback.extract import extract_page


def test_stacked_red_lines_merge_into_one_remark(page_builder):
    page = page_builder.text((300, 300), "Toleranz\nfehlt").build()
    pm = extract_page(page)
    assert [c.text for c in pm.comments] == ["Toleranz\nfehlt"]
    assert pm.comments[0].n_spans == 2 and pm.n_red_spans == 2


def test_spans_on_one_line_join_with_a_space(page_builder):
    page = page_builder.text((300, 300), "Wert").text((330, 300), "falsch").build()
    assert [c.text for c in extract_page(page).comments] == ["Wert falsch"]


def test_distant_remarks_stay_separate_and_are_numbered_top_down(page_builder):
    page = page_builder.text((300, 400), "unten").text((300, 100), "oben").build()
    pm = extract_page(page)
    assert [(c.id, c.text) for c in pm.comments] == [("c1", "oben"), ("c2", "unten")]


def test_drawing_text_in_other_colours_is_never_a_remark(page_builder):
    page = page_builder.text((300, 300), "GEHEIM 42,5", color=(0, 0, 0)).build()
    pm = extract_page(page)
    assert pm.comments == [] and pm.n_red_spans == 0
```

- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError: app.feedback.extract`)

Run: `.venv/bin/python -m pytest tests/feedback/test_extract.py -q`

- [ ] **Step 3: Implement (remarks only; balloons and marks are stubs filled in Tasks 4-5)**

`app/feedback/extract.py`:

```python
"""Read one marked-up feedback page into typed primitives. No linking rules.

What the page holds (measured on the client's returned files):
* the client's remarks are RED text spans in the page content;
* our balloons are BLUE: a number span inside a circle path, plus a leader
  line from the rim (app/pipeline/ballooned_pdf.py draws them);
* every client mark is a red annotation: Line (arrowhead or none), Square,
  Circle, Ink.
"""
from math import hypot

import fitz

from .geom import centre, union
from .model import Balloon, Comment, Mark, PageMarks

BALLOON_RADIUS = 9.0   # our export's radius; used only when no circle path is found
RIM_TOL = 1.5          # a leader starts on the rim: |distance to centre - r| below this
LINE_GAP_FACTOR = 1.5  # spans stack into one remark when the vertical gap < this x line height


def colour_family(rgb):
    if not rgb:
        return "none"
    r, g, b = rgb[:3]
    if r > 0.6 and g < 0.4 and b < 0.4:
        return "red"
    if b > 0.6 and r < 0.4:
        return "blue"
    return "other"


def _span_rgb(c):
    return (((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, (c & 255) / 255.0)


def _spans(page):
    red, blue = [], []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                text = s["text"].strip()
                if not text:
                    continue
                fam = colour_family(_span_rgb(s["color"]))
                item = (text, tuple(s["bbox"]))
                if fam == "red":
                    red.append(item)
                elif fam == "blue":
                    blue.append(item)
    return red, blue


def _joins(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    h = max(ay1 - ay0, by1 - by0)
    x_ov = min(ax1, bx1) - max(ax0, bx0)
    y_ov = min(ay1, by1) - max(ay0, by0)
    if y_ov > 0:                      # same line: join across a gap under one line height
        return -x_ov < h
    v_gap = max(by0 - ay1, ay0 - by1)
    return x_ov > 0 and v_gap < LINE_GAP_FACTOR * h


def merge_spans(spans):
    """Union-find red spans into remark blocks; ids c1.. in reading order."""
    n = len(spans)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if _joins(spans[i][1], spans[j][1]):
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(spans[i])
    blocks = []
    for members in groups.values():
        members.sort(key=lambda s: (s[1][1], s[1][0]))
        lines = []  # [bottom_y, [(x0, text), ...]]
        for text, bb in members:
            if lines and bb[1] < lines[-1][0] - 0.5 * (bb[3] - bb[1]):
                lines[-1][1].append((bb[0], text))
                lines[-1][0] = max(lines[-1][0], bb[3])
            else:
                lines.append([bb[3], [(bb[0], text)]])
        text = "\n".join(" ".join(t for _, t in sorted(ts)) for _, ts in lines)
        blocks.append((text, union(bb for _, bb in members), len(members)))
    blocks.sort(key=lambda b: (b[1][1], b[1][0]))
    return [Comment(id=f"c{i + 1}", text=t, bbox=bb, n_spans=k)
            for i, (t, bb, k) in enumerate(blocks)]


def _balloons(page, blue_spans):
    return []


def _marks(page):
    return [], []


def extract_page(page) -> PageMarks:
    red, blue = _spans(page)
    marks, unused = _marks(page)
    return PageMarks(comments=merge_spans(red), balloons=_balloons(page, blue),
                     marks=marks, unused_annots=unused, n_red_spans=len(red),
                     n_annots=len(marks) + len(unused), rotation=page.rotation)
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`
Expected: all pass. If `test_stacked_red_lines_merge_into_one_remark` fails, print the two span bboxes in the test (do not loosen `LINE_GAP_FACTOR` beyond the spec without noting it in the commit).

- [ ] **Step 5: Commit**

```bash
git add tests/feedback/conftest.py tests/feedback/test_extract.py app/feedback/extract.py
git commit -m "Extract the client's red remarks from a feedback page

Remarks are red text spans in the page content; spans merge into one
remark by line adjacency so a multi-line note stays one unit.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: recover our balloons (seam with the real exporter)

**Files:**
- Modify: `app/feedback/extract.py` (replace the `_balloons` stub)
- Test: `tests/feedback/test_extract.py`

- [ ] **Step 1: Append failing tests**

```python
def test_balloon_number_centre_and_leader_end_come_back(page_builder):
    # Exporter: circle r=9 around (100,100), leader to 2.5pt short of box x0=150.
    page = page_builder.balloon(7, (100, 100), (150, 90, 200, 110)).build()
    (b,) = extract_page(page).balloons
    assert b.pos == 7 and abs(b.radius - 9) < 0.5
    assert abs(b.centre[0] - 100) < 0.5 and abs(b.centre[1] - 100) < 0.5
    assert abs(b.leader_end[0] - 147.5) < 0.6 and abs(b.leader_end[1] - 100) < 0.6


def test_balloon_without_leader_and_two_digit_numbers(page_builder):
    # box around the centre -> the exporter draws no leader
    page = page_builder.balloon(12, (300, 300), (290, 290, 310, 310)).build()
    (b,) = extract_page(page).balloons
    assert b.pos == 12 and b.leader_end is None


def test_black_digits_are_not_balloons(page_builder):
    page = page_builder.text((300, 300), "42", color=(0, 0, 0)).build()
    assert extract_page(page).balloons == []
```

- [ ] **Step 2: Run, expect FAIL** (balloons list empty)

Run: `.venv/bin/python -m pytest tests/feedback/test_extract.py -q`

- [ ] **Step 3: Replace the `_balloons` stub**

```python
def _blue_geometry(page):
    """Our balloon circles (blue paths made only of curves, square bbox) and
    every blue straight segment (leader candidates)."""
    circles, segments = [], []
    for d in page.get_drawings():
        if colour_family(d.get("color")) != "blue":
            continue
        items, r = d["items"], d["rect"]
        if items and all(it[0] == "c" for it in items) and abs(r.width - r.height) < 1.0:
            circles.append(((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0, r.width / 2.0))
        for it in items:
            if it[0] == "l":
                segments.append(((it[1].x, it[1].y), (it[2].x, it[2].y)))
    return circles, segments


def _balloons(page, blue_spans):
    circles, segments = _blue_geometry(page)
    out = []
    for text, bb in blue_spans:
        if not text.isdigit():
            continue
        mid = centre(bb)
        circ = next((c for c in circles if hypot(c[0] - mid[0], c[1] - mid[1]) <= c[2]), None)
        cx, cy, r = circ if circ else (mid[0], mid[1], BALLOON_RADIUS)
        end = None
        for a, b in segments:
            for near, far in ((a, b), (b, a)):
                if abs(hypot(near[0] - cx, near[1] - cy) - r) <= RIM_TOL:
                    end = far
        out.append(Balloon(pos=int(text), centre=(cx, cy), radius=r, leader_end=end))
    return out
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/extract.py tests/feedback/test_extract.py
git commit -m "Recover our balloons from a returned feedback page

Number, centre and leader end come from the blue primitives the exporter
draws; the tests draw them with the real render_ballooned_pdf so a change
to the balloon style breaks here instead of silently finding nothing.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: read the red annotations

**Files:**
- Modify: `app/feedback/extract.py` (replace the `_marks` stub)
- Test: `tests/feedback/test_extract.py`

- [ ] **Step 1: Append failing tests**

```python
def test_arrow_points_are_tail_then_head_whichever_end_has_the_head(page_builder):
    page = (page_builder.arrow((10, 10), (100, 50))
            .line((200, 10), (300, 50), start_head=True).build())
    a, b = extract_page(page).marks
    assert (a.kind, a.points) == ("arrow", [(10, 10), (100, 50)])
    assert (b.kind, b.points) == ("arrow", [(300, 50), (200, 10)])


def test_plain_line_rect_circle_ink(page_builder):
    page = (page_builder.line((10, 10), (50, 10)).rect((100, 100, 150, 150))
            .circle((200, 200, 260, 240)).ink([[(400, 100), (440, 140)], [(440, 100), (400, 140)]])
            .build())
    kinds = [m.kind for m in extract_page(page).marks]
    assert kinds == ["line", "rect", "circle", "ink"]
    ink = extract_page(page).marks[3]
    assert len(ink.strokes) == 2 and len(ink.points) == 4


def test_non_red_annotations_are_listed_unused_and_counted(page_builder):
    page = page_builder.rect((100, 100, 150, 150), color=(0, 0, 1)).rect((200, 200, 250, 250)).build()
    pm = extract_page(page)
    assert [m.kind for m in pm.marks] == ["rect"]
    assert pm.unused_annots == ["a1:Square"] and pm.n_annots == 2
```

- [ ] **Step 2: Run, expect FAIL**

Run: `.venv/bin/python -m pytest tests/feedback/test_extract.py -q`

- [ ] **Step 3: Replace the `_marks` stub**

```python
def _marks(page):
    """Red annotations -> Marks (ids m1.. in annotation order); anything else
    is listed as 'a<n>:<Subtype>' so the report can account for it."""
    marks, unused = [], []
    for i, a in enumerate(page.annots() or []):
        name = a.type[1]
        if colour_family((a.colors or {}).get("stroke")) != "red":
            unused.append(f"a{i + 1}:{name}")
            continue
        mid, rect = f"m{len(marks) + 1}", tuple(a.rect)
        if name == "Line":
            v = [tuple(p) for p in a.vertices]
            start_head, end_head = (e != fitz.PDF_ANNOT_LE_NONE for e in a.line_ends)
            if end_head and not start_head:
                marks.append(Mark(mid, "arrow", [v[0], v[1]], rect))
            elif start_head and not end_head:
                marks.append(Mark(mid, "arrow", [v[1], v[0]], rect))
            else:
                marks.append(Mark(mid, "line", [v[0], v[1]], rect))
        elif name == "Square":
            marks.append(Mark(mid, "rect", [], rect))
        elif name == "Circle":
            marks.append(Mark(mid, "circle", [], rect))
        elif name == "Ink":
            strokes = [[tuple(p) for p in s] for s in a.vertices]
            marks.append(Mark(mid, "ink", [p for s in strokes for p in s], rect, strokes))
        else:
            unused.append(f"a{i + 1}:{name}")
    return marks, unused
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/extract.py tests/feedback/test_extract.py
git commit -m "Read the client's red annotations as typed marks

Arrows are normalised to [tail, head] whichever end carries the head;
non-red or unknown annotations are listed so the report can account for
every annotation on the page.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: crosses

**Files:**
- Create: `app/feedback/crosses.py`, `tests/feedback/test_crosses.py`

- [ ] **Step 1: Write failing tests**

`tests/feedback/test_crosses.py`:

```python
from app.feedback.crosses import find_crosses
from app.feedback.model import Mark


def L(id, a, b):
    return Mark(id, "line", [a, b], (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))


def test_two_lines_crossing_mid_way_are_one_cross():
    crosses, rest = find_crosses([L("m1", (0, 0), (20, 20)), L("m2", (20, 0), (0, 20))])
    assert [c.mark_ids for c in crosses] == [["m1", "m2"]] and rest == []
    assert crosses[0].rect == (0, 0, 20, 20)


def test_a_t_or_l_junction_is_not_a_cross():
    # m2 meets m1 at m2's END: a leader touching a line, not an X
    crosses, rest = find_crosses([L("m1", (0, 10), (20, 10)), L("m2", (10, 10), (10, 30))])
    assert crosses == [] and len(rest) == 2


def test_parallel_lines_are_not_a_cross():
    crosses, _ = find_crosses([L("m1", (0, 0), (20, 0)), L("m2", (0, 5), (20, 5))])
    assert crosses == []


def test_two_stroke_ink_x_is_a_cross_and_one_stroke_ink_is_not():
    x = Mark("m1", "ink", [], (0, 0, 20, 20), [[(0, 0), (20, 20)], [(20, 0), (0, 20)]])
    squiggle = Mark("m2", "ink", [], (50, 50, 70, 70), [[(50, 50), (70, 70)]])
    crosses, rest = find_crosses([x, squiggle])
    assert [c.mark_ids for c in crosses] == [["m1"]] and [m.id for m in rest] == ["m2"]


def test_a_third_line_is_left_over():
    crosses, rest = find_crosses([L("m1", (0, 0), (20, 20)), L("m2", (20, 0), (0, 20)),
                                  L("m3", (100, 0), (100, 50))])
    assert len(crosses) == 1 and [m.id for m in rest] == ["m3"]
```

- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError`)

Run: `.venv/bin/python -m pytest tests/feedback/test_crosses.py -q`

- [ ] **Step 3: Implement**

`app/feedback/crosses.py`:

```python
"""Find the client's crosses: 'discard this balloon / ignore this area'.

Kept apart from link.py because it is the rule most likely to need tuning on
real pages. A cross is two plain lines (or the two strokes of one ink mark)
that cross inside the middle of BOTH strokes -- an X, not a T or an L, which
is what a leader touching a frame looks like.
"""
from .geom import segment_params, union
from .model import Cross

MID_LO, MID_HI = 0.2, 0.8


def _is_x(p1, p2, q1, q2):
    tu = segment_params(p1, p2, q1, q2)
    return tu is not None and MID_LO <= tu[0] <= MID_HI and MID_LO <= tu[1] <= MID_HI


def find_crosses(marks):
    """-> (crosses, the marks not consumed by one)."""
    crosses, used = [], set()
    lines = [m for m in marks if m.kind == "line"]
    for i, a in enumerate(lines):
        if a.id in used:
            continue
        for b in lines[i + 1:]:
            if b.id in used:
                continue
            if _is_x(a.points[0], a.points[1], b.points[0], b.points[1]):
                crosses.append(Cross(f"x{len(crosses) + 1}", [a.id, b.id], union([a.rect, b.rect])))
                used |= {a.id, b.id}
                break
    for m in marks:
        if m.kind == "ink" and len(m.strokes) == 2:
            s1, s2 = m.strokes
            if len(s1) >= 2 and len(s2) >= 2 and _is_x(s1[0], s1[-1], s2[0], s2[-1]):
                crosses.append(Cross(f"x{len(crosses) + 1}", [m.id], m.rect))
                used.add(m.id)
    return crosses, [m for m in marks if m.id not in used]
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/crosses.py tests/feedback/test_crosses.py
git commit -m "Detect the client's crosses (two crossing lines or a 2-stroke ink)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: linking, rules 2-3 (crosses, arrows)

**Files:**
- Create: `app/feedback/link.py`, `tests/feedback/test_link.py`

- [ ] **Step 1: Write failing tests**

`tests/feedback/test_link.py`:

```python
from app.feedback.link import link_page
from app.feedback.model import Balloon, Comment, Mark, PageMarks


def B(pos, x, y, leader_end=None):
    return Balloon(pos, (x, y), 9.0, leader_end)


def C(id, bbox, text="remark"):
    return Comment(id, text, bbox)


def M(id, kind, points=(), rect=None, strokes=()):
    pts = list(points)
    if rect is None:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        rect = (min(xs), min(ys), max(xs), max(ys))
    return Mark(id, kind, pts, rect, [list(s) for s in strokes])


def run(comments=(), balloons=(), marks=()):
    return link_page(PageMarks(list(comments), list(balloons), list(marks)))


def by_method(res, method):
    return [l for l in res.links if l.method == method]


# --- rule 2: crosses -------------------------------------------------------

def test_cross_over_a_balloon_discards_it():
    res = run(balloons=[B(7, 100, 100), B(8, 300, 300)],
              marks=[M("m1", "line", [(90, 90), (110, 110)]), M("m2", "line", [(110, 90), (90, 110)])])
    (l,) = by_method(res, "cross")
    assert (l.balloon_pos, l.verdict, l.mark_ids) == ([7], "discard", ["m1", "m2"])
    assert l.id not in res.unresolved


def test_cross_over_no_balloon_marks_an_ignored_region():
    res = run(balloons=[B(7, 100, 100)],
              marks=[M("m1", "line", [(390, 390), (410, 410)]), M("m2", "line", [(410, 390), (390, 410)])])
    (l,) = by_method(res, "cross")
    assert (l.balloon_pos, l.verdict) == ([], "ignore_region")


# --- rule 3: arrows --------------------------------------------------------

def test_arrow_from_a_remark_to_a_balloon():
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 200, 200)],
              marks=[M("m1", "arrow", [(82, 20), (190, 195)])])
    (l,) = by_method(res, "arrow")
    assert (l.comment_id, l.balloon_pos) == ("c1", [7])


def test_arrow_into_a_frame_links_every_balloon_in_it():
    res = run(comments=[C("c1", (10, 10, 80, 22))],
              balloons=[B(3, 210, 210), B(4, 240, 240), B(9, 500, 500)],
              # head at (250,205): inside the frame, > 12 pt from both balloon rims
              marks=[M("m1", "arrow", [(82, 20), (250, 205)]),
                     M("m2", "rect", rect=(195, 195, 260, 260))])
    (l,) = by_method(res, "arrow")
    assert (l.comment_id, l.mark_ids, l.balloon_pos) == ("c1", ["m1", "m2"], [3, 4])


def test_arrow_into_empty_space_is_a_region():
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 500, 500)],
              marks=[M("m1", "arrow", [(82, 20), (300, 300)])])
    (l,) = by_method(res, "arrow")
    assert l.balloon_pos == [] and l.region == (300, 300, 300, 300)


def test_arrow_without_a_remark_at_its_tail_is_unresolved():
    res = run(balloons=[B(7, 200, 200)], marks=[M("m1", "arrow", [(20, 20), (190, 195)])])
    (l,) = by_method(res, "arrow")
    assert l.comment_id is None and l.id in res.unresolved
```

- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError: app.feedback.link`)

Run: `.venv/bin/python -m pytest tests/feedback/test_link.py -q`

- [ ] **Step 3: Implement rules 2, 3 and the shape pass needed for the frame chain**

`app/feedback/link.py`:

```python
"""Link remarks, marks and balloons on one page. Pure geometry, no I/O.

Rules (spec 2026-11-26, applied in this order, a mark consumed once):
2 crosses -> discard / ignore_region; 3 arrows: tail -> remark, head ->
balloon, else frame (chain), else bare region; 4 leaders: remark end + balloon
or frame end; 5 frames: contain balloons by centre OR leader end, remark from
3-4 or the unique nearest; 6 leftover remarks -> nearest_balloon / unanchored;
7 a frame or head with no balloon is a region (balloon_pos == []).
Ambiguity is never guessed: it is recorded and listed in `unresolved`.
"""
from dataclasses import dataclass
from math import hypot
from typing import List

from .crosses import find_crosses
from .geom import contains, in_ellipse, inflate, point_rect_dist, rect_rect_dist
from .model import Link, PageMarks

ARROW_TAIL_INFLATE = 6.0   # a tail this close to a remark's bbox starts at it
HEAD_TO_BALLOON = 12.0     # a head/end this close to a balloon's rim points at it
LEADER_TOUCH = 6.0         # a plain line's end this close to a remark/frame touches it
SHAPE_TOUCH = 3.0          # an arrow head this close to a frame lands in it
NEAREST_MAX = 40.0         # farthest a remark may sit from what it describes
UNIQUE_RATIO = 1.5         # runner-up must be this much farther to call the nearest unique

THRESHOLDS = {
    "ARROW_TAIL_INFLATE": ARROW_TAIL_INFLATE, "HEAD_TO_BALLOON": HEAD_TO_BALLOON,
    "LEADER_TOUCH": LEADER_TOUCH, "SHAPE_TOUCH": SHAPE_TOUCH,
    "NEAREST_MAX": NEAREST_MAX, "UNIQUE_RATIO": UNIQUE_RATIO,
}

SHAPE_KINDS = ("rect", "circle", "ink")  # ink left after crosses = a freehand frame


@dataclass
class LinkResult:
    links: List[Link]
    unresolved: List[str]
    unused_marks: List[str]
    n_crosses: int


def _gap(b, p):
    return hypot(b.centre[0] - p[0], b.centre[1] - p[1]) - b.radius


def _balloon_at(balloons, p):
    near = sorted((_gap(b, p), b.pos) for b in balloons if _gap(b, p) <= HEAD_TO_BALLOON)
    return near[0][1] if near else None


def _comment_touching(comments, p, pad):
    hits = [c for c in comments if contains(inflate(c.bbox, pad), p)]
    return min(hits, key=lambda c: point_rect_dist(p, c.bbox)).id if hits else None


def _shape_at(shapes, p, pad):
    return next((s for s in shapes if contains(inflate(s.rect, pad), p)), None)


def _inside(shape, p):
    return in_ellipse(shape.rect, p) if shape.kind == "circle" else contains(shape.rect, p)


def nearest_unique(dists):
    """dists: [(distance, id)]. -> (id, []) for a clear nearest within
    NEAREST_MAX, (None, [id1, id2]) for a tie, (None, []) for nothing."""
    within = sorted(d for d in dists if d[0] <= NEAREST_MAX)
    if not within:
        return None, []
    if len(within) > 1:
        d1, d2 = within[0][0], within[1][0]
        if d2 == d1 or d2 < UNIQUE_RATIO * d1:
            return None, [within[0][1], within[1][1]]
    return within[0][1], []


def link_page(pm: PageMarks) -> LinkResult:
    crosses, marks = find_crosses(pm.marks)
    comments, balloons = pm.comments, pm.balloons
    links, unused = [], []
    explicit = set()   # remarks tied by an arrow or leader: not up for 'nearest'
    via = {}           # frame id -> [(comment_id, method, [mark ids])]

    def add(**kw):
        links.append(Link(id=f"l{len(links) + 1}", **kw))
        return links[-1]

    # rule 2
    for cr in crosses:
        hit = sorted(b.pos for b in balloons if point_rect_dist(b.centre, cr.rect) <= b.radius)
        add(comment_id=None, mark_ids=list(cr.mark_ids), balloon_pos=hit, method="cross",
            verdict="discard" if hit else "ignore_region", region=cr.rect)

    shapes = [m for m in marks if m.kind in SHAPE_KINDS]

    # rule 3
    for a in (m for m in marks if m.kind == "arrow"):
        tail, head = a.points
        cid = _comment_touching(comments, tail, ARROW_TAIL_INFLATE)
        if cid:
            explicit.add(cid)
        pos = _balloon_at(balloons, head)
        if pos is not None:
            add(comment_id=cid, mark_ids=[a.id], balloon_pos=[pos], method="arrow")
            continue
        s = _shape_at(shapes, head, SHAPE_TOUCH)
        if s is not None:
            via.setdefault(s.id, []).append((cid, "arrow", [a.id]))
            continue
        add(comment_id=cid, mark_ids=[a.id], balloon_pos=[], method="arrow",
            region=(head[0], head[1], head[0], head[1]))

    # rule 5
    for s in shapes:
        inside = sorted(b.pos for b in balloons
                        if _inside(s, b.centre) or (b.leader_end and _inside(s, b.leader_end)))
        entries = via.get(s.id)
        if entries:
            for cid, method, extra in entries:
                add(comment_id=cid, mark_ids=[*extra, s.id], balloon_pos=inside,
                    method=method, region=s.rect)
            continue
        free = [c for c in comments if c.id not in explicit]
        cid, cands = nearest_unique([(rect_rect_dist(c.bbox, s.rect), c.id) for c in free])
        method = "nearest_unique" if cid else ("ambiguous" if cands else "no_remark")
        add(comment_id=cid, mark_ids=[s.id], balloon_pos=inside, method=method,
            ambiguous=bool(cands), candidates=cands, region=s.rect)

    unresolved = [l.id for l in links if l.ambiguous or (l.comment_id is None and not l.verdict)]
    return LinkResult(links, unresolved, unused, len(crosses))
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/link.py tests/feedback/test_link.py
git commit -m "Link crosses and arrows to balloons, frames and remarks

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: linking, rules 4-5 (leaders, frames, nearest-unique)

**Files:**
- Modify: `app/feedback/link.py`
- Test: `tests/feedback/test_link.py`

- [ ] **Step 1: Append failing tests**

```python
# --- rule 4: leaders -------------------------------------------------------

def test_leader_from_a_remark_to_a_balloon():
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 200, 200)],
              marks=[M("m1", "line", [(82, 16), (192, 196)])])
    (l,) = by_method(res, "leader")
    assert (l.comment_id, l.balloon_pos) == ("c1", [7])


def test_leader_from_a_remark_to_a_frame_chains_to_its_balloons():
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(3, 220, 220)],
              marks=[M("m1", "line", [(82, 16), (200, 205)]),
                     M("m2", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "leader")
    assert (l.comment_id, l.mark_ids, l.balloon_pos) == ("c1", ["m1", "m2"], [3])


def test_a_line_touching_no_remark_is_unused():
    res = run(balloons=[B(7, 500, 500)], marks=[M("m1", "line", [(10, 300), (60, 300)])])
    assert res.unused_marks == ["m1"]


# --- rule 5: frames --------------------------------------------------------

def test_frame_holds_a_balloon_whose_leader_points_into_it():
    res = run(comments=[C("c1", (200, 170, 260, 182))],
              balloons=[B(5, 150, 220, leader_end=(210, 220))],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "nearest_unique")
    assert (l.comment_id, l.balloon_pos) == ("c1", [5])


def test_circle_frame_ignores_a_balloon_in_its_bbox_corner():
    res = run(comments=[C("c1", (200, 170, 260, 182))], balloons=[B(5, 202, 202)],
              marks=[M("m1", "circle", rect=(200, 200, 260, 260))])
    assert by_method(res, "nearest_unique")[0].balloon_pos == []


def test_two_remarks_nearly_equidistant_from_a_frame_are_ambiguous():
    res = run(comments=[C("c1", (200, 180, 260, 190)), C("c2", (270, 210, 330, 222))],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "ambiguous")
    assert l.candidates == ["c1", "c2"] and l.comment_id is None and l.id in res.unresolved


def test_frame_with_no_remark_nearby_is_unresolved():
    res = run(comments=[C("c1", (600, 600, 650, 612))], marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "no_remark")
    assert l.id in res.unresolved


def test_frame_with_no_balloon_is_a_region():
    res = run(comments=[C("c1", (200, 180, 260, 190))], balloons=[B(9, 500, 500)],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "nearest_unique")
    assert l.balloon_pos == [] and l.region == (200, 200, 260, 260)


def test_a_remark_tied_by_an_arrow_is_not_also_the_nearest_for_another_frame():
    res = run(comments=[C("c1", (200, 180, 260, 190))], balloons=[B(7, 400, 400)],
              marks=[M("m1", "arrow", [(230, 192), (395, 395)]),
                     M("m2", "rect", rect=(200, 200, 260, 260))])
    assert by_method(res, "arrow")[0].comment_id == "c1"
    assert by_method(res, "no_remark")[0].mark_ids == ["m2"]
```

- [ ] **Step 2: Run, expect FAIL** (no `leader` links; `unused_marks` empty)

Run: `.venv/bin/python -m pytest tests/feedback/test_link.py -q`
Expected: the three rule-4 tests FAIL; rule-5 tests already pass (shape pass exists from Task 7).

- [ ] **Step 3: Insert rule 4 between rule 3 and rule 5 in `link_page`**

```python
    # rule 4
    for ln in (m for m in marks if m.kind == "line"):
        p, q = ln.points
        for end_c, end_t in ((p, q), (q, p)):
            cid = _comment_touching(comments, end_c, LEADER_TOUCH)
            if not cid:
                continue
            pos = _balloon_at(balloons, end_t)
            if pos is not None:
                add(comment_id=cid, mark_ids=[ln.id], balloon_pos=[pos], method="leader")
                explicit.add(cid)
                break
            s = _shape_at(shapes, end_t, LEADER_TOUCH)
            if s is not None:
                via.setdefault(s.id, []).append((cid, "leader", [ln.id]))
                explicit.add(cid)
                break
        else:
            unused.append(ln.id)
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/link.py tests/feedback/test_link.py
git commit -m "Link leaders and frames; record ties instead of guessing

A frame without an arrow or leader takes its remark only when the nearest
one is clearly nearest; otherwise both candidates are kept and the link is
listed as unresolved for the operator (or the stage-B tie-breaker).

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: linking, rule 6 (leftover remarks)

**Files:**
- Modify: `app/feedback/link.py`
- Test: `tests/feedback/test_link.py`

- [ ] **Step 1: Append failing tests**

```python
# --- rule 6: leftover remarks ----------------------------------------------

def test_lone_remark_next_to_exactly_one_balloon():
    res = run(comments=[C("c1", (215, 195, 280, 207))], balloons=[B(7, 200, 200), B(8, 500, 500)])
    (l,) = by_method(res, "nearest_balloon")
    assert (l.comment_id, l.balloon_pos) == ("c1", [7])


def test_remark_between_two_balloons_is_unanchored():
    res = run(comments=[C("c1", (215, 195, 280, 207))], balloons=[B(7, 200, 200), B(8, 295, 200)])
    (l,) = by_method(res, "unanchored")
    assert l.balloon_pos == [] and l.id not in res.unresolved


def test_every_remark_ends_up_in_some_link_even_after_a_tie():
    res = run(comments=[C("c1", (200, 180, 260, 190)), C("c2", (270, 210, 330, 222))],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    assert {l.comment_id for l in res.links if l.comment_id} == {"c1", "c2"}
```

- [ ] **Step 2: Run, expect FAIL**

Run: `.venv/bin/python -m pytest tests/feedback/test_link.py -q`

- [ ] **Step 3: Insert rule 6 after rule 5, before the `unresolved` line**

```python
    # rule 6
    used = {l.comment_id for l in links if l.comment_id}
    for c in comments:
        if c.id in used:
            continue
        near = sorted((point_rect_dist(b.centre, c.bbox) - b.radius, b.pos) for b in balloons)
        near = [pos for g, pos in near if g <= NEAREST_MAX]
        if len(near) == 1:
            add(comment_id=c.id, mark_ids=[], balloon_pos=near, method="nearest_balloon")
        else:
            add(comment_id=c.id, mark_ids=[], balloon_pos=[], method="unanchored")
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/link.py tests/feedback/test_link.py
git commit -m "Give every leftover remark a link: nearest balloon or unanchored

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: read the feedback workbook

**Files:**
- Create: `app/feedback/sheet.py`, `tests/feedback/test_sheet.py`

- [ ] **Step 1: Write failing tests**

`tests/feedback/test_sheet.py`:

```python
from app.feedback.sheet import read_sheet

from .conftest import make_sheet


def test_rows_by_pos_with_yellow_flag_and_column_g(tmp_path):
    path = make_sheet(tmp_path / "p_feedback.xlsx", [
        (1, "Distance", "10", "0,1", "-0,1", False, None),
        (2, "Radius", "1,6", None, None, True, "Siehe Allgemeintoleranz"),
    ])
    rows = read_sheet(path)
    assert sorted(rows) == [1, 2]
    assert (rows[1].nominal, rows[1].upper, rows[1].yellow, rows[1].remark) == ("10", "0,1", False, "")
    assert (rows[2].char_type, rows[2].upper, rows[2].yellow, rows[2].remark) == \
        ("Radius", "", True, "Siehe Allgemeintoleranz")


def test_header_rows_and_blank_lines_are_skipped(tmp_path):
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None)])
    import openpyxl
    wb = openpyxl.load_workbook(path)
    wb.active.append([])
    wb.active.append([None, "stray"])
    wb.save(path)
    assert sorted(read_sheet(path)) == [1]
```

- [ ] **Step 2: Run, expect FAIL**

Run: `.venv/bin/python -m pytest tests/feedback/test_sheet.py -q`

- [ ] **Step 3: Implement**

`app/feedback/sheet.py`:

```python
"""The client's edited copy of our Excel export: values B-E as WE exported
them, the client's yellow fill on rows they touched, their remark in G."""
from dataclasses import dataclass

import openpyxl


@dataclass
class SheetRow:
    pos: int
    char_type: str
    nominal: str
    upper: str
    lower: str
    yellow: bool
    remark: str


def _is_yellow(cell):
    fill = cell.fill
    if not fill or not fill.fill_type:
        return False
    c = fill.fgColor
    if c.type == "rgb":
        return str(c.rgb).upper().endswith("FFFF00")
    return c.type == "indexed" and c.indexed in (5, 13)


def _s(v):
    return "" if v is None else str(v).strip()


def read_sheet(path):
    wb = openpyxl.load_workbook(path)
    ws = wb["Inspection"] if "Inspection" in wb.sheetnames else wb.worksheets[0]
    rows = {}
    for r in range(3, ws.max_row + 1):
        a = ws.cell(row=r, column=1).value
        try:
            pos = int(a)
        except (TypeError, ValueError):
            continue
        cells = [ws.cell(row=r, column=c) for c in range(1, 8)]
        rows[pos] = SheetRow(pos, *(_s(cells[i].value) for i in (1, 2, 3, 4)),
                             yellow=any(_is_yellow(c) for c in cells), remark=_s(cells[6].value))
    return rows
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add app/feedback/sheet.py tests/feedback/test_sheet.py
git commit -m "Read the client's feedback workbook: values, yellow rows, remarks

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: report — checks, marks JSON, table

**Files:**
- Create: `app/feedback/report.py`, `tests/feedback/test_report.py`

- [ ] **Step 1: Write failing tests**

`tests/feedback/test_report.py`:

```python
import json

from app.feedback.extract import extract_page
from app.feedback.link import link_page
from app.feedback.report import build_checks, marks_json, table_md
from app.feedback.sheet import SheetRow


def row(pos, remark="", yellow=False):
    return SheetRow(pos, "Distance", "10", "0,1", "-0,1", yellow, remark)


def page_with_markup(page_builder):
    return (page_builder
            .balloon(1, (100, 100), (150, 90, 200, 110))
            .balloon(2, (100, 300), (150, 290, 200, 310))
            .text((400, 400), "GEHEIM 42,5", color=(0, 0, 0))       # drawing text
            .text((250, 200), "Nennmass ist 5")                      # remark
            .arrow((250, 202), (108, 298))                           # remark -> balloon 2
            .line((90, 90), (110, 110)).line((110, 90), (90, 110))   # cross over balloon 1
            .build())


def test_checks_pass_on_a_consistent_page(page_builder):
    pm = extract_page(page_with_markup(page_builder))
    lr = link_page(pm)
    chk = build_checks(pm, lr, {1: row(1), 2: row(2)})
    assert chk["problems"] == [] and chk["n_balloons"] == 2


def test_checks_name_missing_and_extra_positions(page_builder):
    pm = extract_page(page_with_markup(page_builder))
    chk = build_checks(pm, link_page(pm), {2: row(2), 3: row(3)})
    assert chk["missing_pos"] == [3] and chk["extra_pos"] == [1] and len(chk["problems"]) == 2


def test_table_joins_excel_remark_pdf_verdict_and_pdf_remark(page_builder):
    pm = extract_page(page_with_markup(page_builder))
    lr = link_page(pm)
    rows = {1: row(1, "Falsch erkannt", yellow=True), 2: row(2)}
    md = table_md("P1", pm, lr, rows, build_checks(pm, lr, rows))
    line1 = next(l for l in md.splitlines() if l.startswith("| 1 |"))
    line2 = next(l for l in md.splitlines() if l.startswith("| 2 |"))
    assert "Falsch erkannt" in line1 and "discard" in line1 and "| Y |" in line1
    assert "Nennmass ist 5" in line2 and "arrow" in line2


def test_drawing_text_never_reaches_the_output(page_builder):
    pm = extract_page(page_with_markup(page_builder))
    lr = link_page(pm)
    rows = {1: row(1), 2: row(2)}
    chk = build_checks(pm, lr, rows)
    blob = json.dumps(marks_json("P1", pm, lr, chk)) + table_md("P1", pm, lr, rows, chk)
    assert "GEHEIM" not in blob and "42,5" not in blob


def test_pipes_and_newlines_cannot_break_the_table(page_builder):
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build())
    lr = link_page(pm)
    rows = {1: row(1, "a | b\nc")}
    md = table_md("P1", pm, lr, rows, build_checks(pm, lr, rows))
    assert "a \\| b<br>c" in md
```

- [ ] **Step 2: Run, expect FAIL**

Run: `.venv/bin/python -m pytest tests/feedback/test_report.py -q`

- [ ] **Step 3: Implement**

`app/feedback/report.py`:

```python
"""Join a page's links with the feedback sheet: checks, marks JSON, table.

Output carries the client's remark text and OUR exported values only -- never
other drawing text (extract.py keeps only red and blue spans) -- by the
operator's decision of 2026-11-26 (docs/eval/DATA-HANDLING.md, "Client
feedback"). It is written under the git-ignored feedback/out.
"""
from dataclasses import asdict
from math import hypot

from . import crosses, extract, link
from .geom import centre


def thresholds():
    return {"LINE_GAP_FACTOR": extract.LINE_GAP_FACTOR, "RIM_TOL": extract.RIM_TOL,
            "CROSS_MID": [crosses.MID_LO, crosses.MID_HI], **link.THRESHOLDS}


def build_checks(pm, lr, rows):
    found = [b.pos for b in pm.balloons]
    dup = sorted({p for p in found if found.count(p) > 1})
    missing = sorted(set(rows) - set(found))
    extra = sorted(set(found) - set(rows))
    consumed = {m for l in lr.links for m in l.mark_ids}
    unaccounted = sorted({m.id for m in pm.marks} - consumed - set(lr.unused_marks))
    unlinked = sorted({c.id for c in pm.comments} - {l.comment_id for l in lr.links})
    spans = sum(c.n_spans for c in pm.comments)
    problems = []
    if missing:
        problems.append(f"sheet rows with no balloon on the page: {missing}")
    if extra:
        problems.append(f"balloons with no sheet row: {extra}")
    if dup:
        problems.append(f"balloon numbers found more than once: {dup}")
    if spans != pm.n_red_spans:
        problems.append(f"red spans {pm.n_red_spans} != spans in remarks {spans}")
    if unaccounted:
        problems.append(f"marks neither linked nor listed unused: {unaccounted}")
    if unlinked:
        problems.append(f"remarks in no link: {unlinked}")
    if pm.rotation:
        problems.append(f"page rotated {pm.rotation} deg: annotation and text coordinates may disagree")
    return {"n_balloons": len(found), "n_rows": len(rows), "missing_pos": missing,
            "extra_pos": extra, "duplicate_pos": dup, "n_red_spans": pm.n_red_spans,
            "spans_in_remarks": spans, "n_annots": pm.n_annots,
            "unused_annots": list(pm.unused_annots), "unused_marks": list(lr.unused_marks),
            "unaccounted_marks": unaccounted, "unlinked_remarks": unlinked,
            "n_unresolved": len(lr.unresolved), "problems": problems}


def marks_json(part, pm, lr, chk):
    return {"kind": "feedback-marks", "part": part, "thresholds": thresholds(),
            "comments": [asdict(c) for c in pm.comments],
            "balloons": [asdict(b) for b in pm.balloons],
            "marks": [asdict(m) for m in pm.marks],
            "links": [asdict(l) for l in lr.links],
            "unresolved": list(lr.unresolved), "checks": chk}


def _cell(v):
    return str(v).replace("|", "\\|").replace("\n", "<br>")


def _nearest(balloons, p, k=3):
    return [b.pos for b in sorted(balloons, key=lambda b: hypot(b.centre[0] - p[0], b.centre[1] - p[1]))[:k]]


def table_md(part, pm, lr, rows, chk):
    text = {c.id: c.text for c in pm.comments}
    bbox = {c.id: c.bbox for c in pm.comments}
    by_pos = {}
    for l in lr.links:
        for p in l.balloon_pos:
            by_pos.setdefault(p, []).append(l)
    out = [f"# Feedback {part}", "",
           f"checks: {'OK' if not chk['problems'] else 'PROBLEMS'}"
           f" (balloons {chk['n_balloons']}, sheet rows {chk['n_rows']}, unresolved {chk['n_unresolved']})"]
    out += [f"- {p}" for p in chk["problems"]]
    out += ["", "| Pos | Merkmal | Nennmaß | O-TOL | U-TOL | yellow | Excel G | PDF verdict | PDF remark(s) | method |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for pos in sorted(rows):
        r, ls = rows[pos], by_pos.get(pos, [])
        cells = (pos, r.char_type, r.nominal, r.upper, r.lower, "Y" if r.yellow else "", r.remark,
                 ", ".join(sorted({l.verdict for l in ls if l.verdict})),
                 " / ".join(text[l.comment_id] for l in ls if l.comment_id),
                 ", ".join(l.method for l in ls))
        out.append("| " + " | ".join(_cell(c) for c in cells) + " |")

    def where(l):
        if l.region:
            return centre(l.region)
        return centre(bbox[l.comment_id]) if l.comment_id else (0.0, 0.0)

    def section(title, ls):
        out.extend(["", f"## {title} ({len(ls)})"])
        for l in ls:
            remark = text[l.comment_id] if l.comment_id else "(no remark)"
            cands = " | candidates: " + " / ".join(text[c] for c in l.candidates) if l.candidates else ""
            out.append(f"- {l.id} [{l.method}] {_cell(remark)}{_cell(cands)}"
                       f" — near balloons {_nearest(pm.balloons, where(l))}")

    section("region_no_balloon", [l for l in lr.links if not l.balloon_pos and l.method
                                  not in ("unanchored", "cross")])
    section("ignore_region (cross over no balloon)", [l for l in lr.links if l.verdict == "ignore_region"])
    section("unanchored remarks", [l for l in lr.links if l.method == "unanchored"])
    unresolved = set(lr.unresolved)
    section("unresolved", [l for l in lr.links if l.id in unresolved])
    return "\n".join(out) + "\n"
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`
If `test_checks_pass_on_a_consistent_page` fails on `remarks in no link`, print `lr.links` in the test: the arrow tail at (250,202) must sit inside the remark bbox inflated by 6 pt.

- [ ] **Step 5: Commit**

```bash
git add app/feedback/report.py tests/feedback/test_report.py
git commit -m "Report feedback per balloon with reconciliation checks

One table row per Excel position joins our values, the client's Excel
remark, the PDF verdict and the PDF remark; checks account for every
balloon, red span, annotation and remark, so a missed primitive is named
rather than silently dropped.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: the operator CLI `read_feedback.py`

**Files:**
- Create: `read_feedback.py`, `tests/feedback/test_cli.py`

- [ ] **Step 1: Write failing tests**

`tests/feedback/test_cli.py`:

```python
import json

import read_feedback

from .conftest import make_sheet


def _setup(page_builder, tmp_path, rows_in_sheet=(1,)):
    pdfs, sheets, out = tmp_path / "pdfs", tmp_path / "sheets", tmp_path / "out"
    pdfs.mkdir(); sheets.mkdir()
    page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).text((112, 60), "falsch")
    page_builder.save(pdfs / "P1_ballooned_feedback.pdf")
    make_sheet(sheets / "P1_feedback.xlsx",
               [(p, "Distance", "10", None, None, False, None) for p in rows_in_sheet])
    return ["--pdfs", str(pdfs), "--sheets", str(sheets), "--out", str(out)], out


def test_refuses_inside_an_agent_session(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert read_feedback.main(["--pdfs", str(tmp_path)]) == 2


def test_writes_marks_and_table_and_prints_counts_only(page_builder, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    assert read_feedback.main(argv) == 0
    data = json.loads((out / "P1.marks.json").read_text())
    assert data["kind"] == "feedback-marks" and data["checks"]["problems"] == []
    assert (out / "P1.table.md").read_text().startswith("# Feedback P1")
    printed = capsys.readouterr().out
    assert "P1:" in printed and "falsch" not in printed


def test_a_failed_check_exits_1_but_still_writes(page_builder, tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path, rows_in_sheet=(1, 2))
    assert read_feedback.main(argv) == 1
    assert (out / "P1.table.md").exists()


def test_a_page_without_its_sheet_is_skipped(page_builder, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    argv, out = _setup(page_builder, tmp_path)
    (tmp_path / "sheets" / "P1_feedback.xlsx").unlink()
    assert read_feedback.main(argv) == 1
    assert "SKIP P1" in capsys.readouterr().out
```

- [ ] **Step 2: Run, expect FAIL** (`ModuleNotFoundError: read_feedback`)

Run: `.venv/bin/python -m pytest tests/feedback/test_cli.py -q`

- [ ] **Step 3: Implement**

`read_feedback.py`:

```python
"""Read the client's marked-up feedback PDFs into per-balloon tables.

Operator tool: it opens client drawings, so it is NOT in the agent allowlist
and must be run from your own terminal:

    python read_feedback.py

Pairs <pdfs>/<part>_ballooned_feedback.pdf with <sheets>/<part>_feedback.xlsx
and writes <out>/<part>.marks.json and <out>/<part>.table.md. Defaults: PDFs
in the protected root's feedback/pdf, sheets in this repo's git-ignored
feedback/, output in feedback/out. The output holds the client's remark text
and our exported values (docs/eval/DATA-HANDLING.md, "Client feedback"); the
terminal gets counts only. Exit 0 all checks pass, 1 a check failed or a pair
was skipped (files still written), 2 refused / nothing to read.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import fitz

from app.feedback.extract import extract_page
from app.feedback.link import link_page
from app.feedback.report import build_checks, marks_json, table_md
from app.feedback.sheet import read_sheet

REPO = Path(__file__).resolve().parent
SUFFIX = "_ballooned_feedback.pdf"


def main(argv=None) -> int:
    # Second line behind the Bash guard, as in export_share.py: an agent
    # session sets CLAUDECODE, and this opens client drawings.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    root = Path(os.environ.get("SINDRI_CLIENT_ROOT", str(Path.home() / "sindri-client-data")))
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdfs", default=str(root / "feedback" / "pdf"))
    ap.add_argument("--sheets", default=str(REPO / "feedback"))
    ap.add_argument("--out", default=str(REPO / "feedback" / "out"))
    a = ap.parse_args(argv)
    pdfs = sorted(Path(a.pdfs).glob("*" + SUFFIX))
    if not pdfs:
        print(f"no *{SUFFIX} under --pdfs", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    status = 0
    for pdf in pdfs:
        part = pdf.name[: -len(SUFFIX)]
        sheet = Path(a.sheets) / f"{part}_feedback.xlsx"
        if not sheet.exists():
            print(f"SKIP {part}: no feedback workbook")
            status = 1
            continue
        doc = fitz.open(pdf)
        if doc.page_count != 1:
            print(f"WARN {part}: {doc.page_count} pages, reading page 1 only")
        pm = extract_page(doc[0])
        doc.close()
        lr = link_page(pm)
        rows = read_sheet(sheet)
        chk = build_checks(pm, lr, rows)
        (out / f"{part}.marks.json").write_text(
            json.dumps(marks_json(part, pm, lr, chk), ensure_ascii=False, indent=1))
        (out / f"{part}.table.md").write_text(table_md(part, pm, lr, rows, chk))
        print(f"{part}: remarks={len(pm.comments)} balloons={len(pm.balloons)} rows={len(rows)}"
              f" links={len(lr.links)} crosses={lr.n_crosses} unresolved={len(lr.unresolved)}"
              f" problems={len(chk['problems'])}")
        if chk["problems"]:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run, expect PASS**

Run: `.venv/bin/python -m pytest tests/feedback -q`

- [ ] **Step 5: Commit**

```bash
git add read_feedback.py tests/feedback/test_cli.py
git commit -m "Add read_feedback.py, the operator CLI for the feedback reader

Refuses inside an agent session like export_share.py; prints counts only;
a failed check still writes the files and exits 1.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: document the data-handling exception

**Files:**
- Modify: `docs/eval/DATA-HANDLING.md` (new section before `## Honest limits`)

- [ ] **Step 1: Insert the section**

```markdown
## Client feedback (2026-11-26)

The client returned marked-up copies of OUR exported ballooned drawings plus
their edited copies of OUR Excel export. By the operator's decision:

* The **workbooks** live in the repo's git-ignored `feedback/` and MAY enter
  agent context: they are our export plus the client's yellow fills and
  column-G remarks. The Bash guard still denies any command naming a
  spreadsheet, so the operator dumps them (`!` in the session) when needed.
* The **marked-up PDFs** are client drawings and live in the protected root's
  `feedback/pdf/`. Only the operator runs `read_feedback.py` on them.
* Its output, `feedback/out/<part>.marks.json` and `<part>.table.md`, MAY enter
  agent context. It holds the client's red remark text, our blue balloon
  numbers and our exported values only: `app/feedback/extract.py` keeps red and
  blue spans and nothing else, and `tests/feedback/test_report.py` asserts that
  drawing text in any other colour never reaches it. Never commit it;
  `tests/feedback/test_hygiene.py` asserts `feedback/` is ignored.
* Do not quote remark text or values from `feedback/` in committed docs. Write
  findings as counts and categories, as in `docs/eval/`.
```

- [ ] **Step 2: Run the whole suite and the guard self-test**

Run: `.venv/bin/python -m pytest -q`
Expected: previous count (2990 passed, 5 skipped, 1 env per CLAUDE.md §6) plus the new feedback tests, no new failures.

Run: `bash ~/.claude/hooks/test-sindri-guard.sh`
Expected: `51 passed, 0 failed` (unchanged: the guard was not touched).

- [ ] **Step 3: Commit**

```bash
git add docs/eval/DATA-HANDLING.md
git commit -m "Document the client-feedback data-handling exception

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14 (OPERATOR + AGENT): run on the real pages and validate

- [ ] **Step 1 (operator):** in your own terminal, `python read_feedback.py`. Paste the printed count lines back.
- [ ] **Step 2 (agent):** read `feedback/out/*.table.md` (Read tool; never the PDFs). Report per part: check problems, unresolved count, region_no_balloon count.
- [ ] **Step 3 (agent): cross-check.** Every sheet row whose column G refers to a note on the drawing ("siehe Anmerkung ... Zeichnung") must show a PDF remark in its row. List any that do not; each is a rule bug.
- [ ] **Step 4 (operator):** spot-check ~10 links against the PDF on screen (mix of arrow, leader, nearest_unique, nearest_balloon, cross). Report wrong ones by link id.
- [ ] **Step 5 (agent):** for each wrong link, write a failing synthetic test in `tests/feedback/test_link.py` reproducing the geometry (coordinates from `<part>.marks.json`, not client text), fix the rule or constant, commit per fix.
- [ ] **Step 6: stage-B gate.** After fixes: if any page has > 5 unresolved links, or > 10% of all remarks are in unresolved links, write a stage-B plan (HPC VLM tie-breaker reading `unresolved`). Otherwise the operator resolves the residue by hand in the tables. Record the decision and the counts (no client text) in `EXPERIMENTS.md` via the experiment-log skill.
