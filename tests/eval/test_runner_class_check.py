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


def test_a_b3_rule_is_priced_by_name_on_its_own_base(tmp_path):
    run, gold_dir = _write(tmp_path)
    out = tmp_path / "class.json"
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-rules",
                  "overlap_duplicate", "--class-out", str(out)) == 0
    r = json.loads(out.read_text())
    assert list(r["rules"]) == ["overlap_duplicate"]
    assert "material_core" in r["base_flags"]


def test_a_tiny_text_variant_is_priced_by_name_on_the_b3_base(tmp_path):
    """Registration §2: `score --class-check --class-rules tiny_text_<k>`."""
    run, gold_dir = _write(tmp_path)
    out = tmp_path / "class.json"
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-rules",
                  "tiny_text_055", "--class-out", str(out)) == 0
    r = json.loads(out.read_text())
    assert list(r["rules"]) == ["tiny_text_055"]
    assert "material_core" in r["base_flags"]


def test_mixing_tiny_text_and_b1_rules_fails_before_scoring(tmp_path, capsys):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-rules",
                  "tiny_text_045,count_multiplier") == 1
    assert not (tmp_path / "r.report.json").exists()
    assert "different bases" in capsys.readouterr().err


def test_mixing_b1_and_b3_rules_fails_before_scoring(tmp_path, capsys):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--class-check", "--class-rules",
                  "overlap_duplicate,count_multiplier") == 1
    assert not (tmp_path / "r.report.json").exists()
    assert "different bases" in capsys.readouterr().err
