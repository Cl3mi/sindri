"""score --proposal-check (arm B) renders the drawings, proposes text lines with
the named source and writes COUNTS to a file an agent may read; like every
other check it leaves the scored report byte-identical. A source that cannot
run is refused before any client data loads, never measured as "finds
nothing"."""
import json
import shutil

import pytest

from app.eval import runner
from tests.eval.test_runner_second_read import _inputs, _score

needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None,
                                     reason="tesseract binary not installed")


@needs_tesseract
def test_proposal_check_writes_a_counts_only_digest(tmp_path):
    run, gold_dir, pdfs = _inputs(tmp_path)
    out = tmp_path / "pc.json"
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--proposal-check", "--proposal-source", "tesseract",
                  "--proposal-out", str(out)) == 0
    text = out.read_text()
    assert next(iter(json.loads(text))) == "kind"      # the replace-marker leads
    r = json.loads(text)
    assert r["kind"] == "proposal-check-digest"
    assert r["source"] == "tesseract"
    assert r["docs"] == 1                     # the drawing was proposed on
    assert "isolated_covered" in r and "far_per_doc" in r
    # B-filter: every subset priced on the real page's views and rectangles.
    assert len(r["filters"]) == 31 and "selected" in r


@needs_tesseract
def test_the_report_is_unchanged_by_the_check(tmp_path):
    run, gold_dir, pdfs = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs)) == 0
    plain = (tmp_path / "r.report.json").read_bytes()
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--proposal-check", "--proposal-source", "tesseract",
                  "--proposal-out", str(tmp_path / "pc.json")) == 0
    assert (tmp_path / "r.report.json").read_bytes() == plain


def test_proposal_check_needs_the_drawings(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--proposal-check") == 1
    assert not (tmp_path / "r.report.json").exists()
    assert "--proposal-check needs --pdfs" in capsys.readouterr().err


def test_proposal_check_needs_a_named_source(tmp_path, capsys):
    """No default: the arm's two runs differ ONLY in the source, so a run
    whose source was left to a default could be filed under the wrong one."""
    run, gold_dir, pdfs = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--proposal-check") == 1
    assert not (tmp_path / "r.report.json").exists()
    assert "--proposal-source" in capsys.readouterr().err


def test_a_source_without_the_check_is_refused(tmp_path, capsys):
    run, gold_dir, pdfs = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--proposal-source", "paddle") == 1
    assert "--proposal-source only means something with --proposal-check" in \
        capsys.readouterr().err


def test_paddle_source_without_paddleocr_is_refused_before_loading(
        tmp_path, capsys, monkeypatch):
    run, gold_dir, pdfs = _inputs(tmp_path)
    monkeypatch.setattr(runner, "_proposal_source_available",
                        lambda source: False)
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--proposal-check", "--proposal-source", "paddle") == 1
    assert not (tmp_path / "r.report.json").exists()
    assert "cannot run here" in capsys.readouterr().err
