"""The JS numbering mirror must order exactly as numbering.py does (F1 design
§5): the review UI renumbers live with the JS copy, the pipeline and export
with this one, and a drift would make the numbers a reviewer saw differ from
the exported ones. Skipped, not failed, without node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.pipeline.numbering import order_indices

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_js_and_python_order_identically(seed):
    r = subprocess.run(["node", str(ROOT / "tests" / "js" / "fuzz_numbering.mjs"), str(seed), "400"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    bad = [i for i, c in enumerate(json.loads(r.stdout))
           if order_indices([tuple(p) for p in c["points"]], c["ids"], c["views"],
                            c["titleBox"], c["membership"], c["outlines"]) != c["order"]]
    assert bad == [], f"{len(bad)} cases differ, first: {bad[:5]}"
