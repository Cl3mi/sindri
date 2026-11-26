"""The feedback tool writes client remark text into feedback/out; none of it
may ever be committable, and the package must stay outside the product and
harness import graphs."""
import ast
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _git_ignored(rel):
    # --no-index: without it git never reports tracked files as ignored, so a
    # "must not be ignored" assertion on committed code would always pass.
    r = subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=REPO)
    if r.returncode == 128:
        pytest.skip("not a git checkout")
    return r.returncode == 0


@pytest.mark.parametrize("rel", ["feedback/out/p.table.md", "feedback/out/p.marks.json",
                                 "feedback/notes.txt"])
def test_everything_under_feedback_is_git_ignored(rel):
    # *.xlsx / *.pdf patterns alone left the tool's markdown and JSON output
    # committable; the whole directory must be ignored.
    assert _git_ignored(rel)


@pytest.mark.parametrize("rel", ["app/feedback/geom.py", "app/feedback/future_module.py",
                                 "tests/feedback/test_geom.py", "tests/feedback/test_future.py"])
def test_feedback_source_and_tests_are_not_ignored(rel):
    """An unanchored `feedback/` rule once ignored the package itself, so new
    modules would silently never be committed."""
    assert not _git_ignored(rel)


def test_feedback_package_imports_neither_pipeline_nor_eval():
    pkg = REPO / "app" / "feedback"
    for py in pkg.rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                # level >= 2 climbs out of app.feedback (`from ..pipeline import x`)
                assert node.level < 2, f"{py.name} climbs out of the package: from {'.' * node.level}{node.module or ''}"
                if node.module:
                    names = [node.module]
            for n in names:
                assert not n.startswith(("app.pipeline", "app.eval")), f"{py.name} imports {n}"
