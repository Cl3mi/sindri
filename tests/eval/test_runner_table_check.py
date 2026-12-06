"""score --table-check (B3b) renders the drawings to find ruled tables and
writes COUNTS to a file an agent may read; the scored report stays
byte-identical, and it refuses to run without the drawings."""
import json

from tests.eval.test_runner_second_read import _inputs, _score


def test_table_check_writes_a_counts_only_digest(tmp_path):
    run, gold_dir, pdfs = _inputs(tmp_path)
    out = tmp_path / "tc.json"
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs), "--table-check",
                  "--table-out", str(out)) == 0
    r = json.loads(out.read_text())
    assert next(iter(r)) == "kind" and r["kind"] == "table-check-digest"
    assert r["no_drawing"] == 0 and "tables" in r and "passes" in r
    assert "material_core" in r["base_flags"]


def test_the_report_is_unchanged_by_the_check(tmp_path):
    run, gold_dir, pdfs = _inputs(tmp_path)
    report = tmp_path / ("r" + ".report.json")
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs)) == 0
    plain = report.read_bytes()
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs), "--table-check") == 0
    assert report.read_bytes() == plain


def test_the_table_check_needs_the_drawings(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--table-check") == 1
    assert not (tmp_path / ("r" + ".report.json")).exists()
    assert "--table-check needs --pdfs" in capsys.readouterr().err
