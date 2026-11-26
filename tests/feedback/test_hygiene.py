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
