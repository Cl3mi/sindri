"""score --policy-check writes counts to a file an agent may read, and leaves
the scored report byte-identical: it is a diagnostic, not a scoring mode."""
import json

from app.eval import runner
from app.eval.dump import save_dump
from tests.eval.test_policy_check import _setup


def _write(tmp_path):
    dumps, golds = _setup()
    run = tmp_path / "run"
    save_dump(dumps["D"], run)
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    (gold_dir / "D.gold.json").write_text(golds["D"].model_dump_json())
    return run, gold_dir


def _score(tmp_path, run, gold_dir, *extra):
    return runner.main(["score", "--run", str(run), "--gold", str(gold_dir),
                        "--name", "t", "--out", str(tmp_path / "r.report.json"),
                        *extra])


def test_policy_check_writes_counts_and_keeps_the_report(tmp_path):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir) == 0
    plain = (tmp_path / "r.report.json").read_text()
    out = tmp_path / "policy.json"
    assert _score(tmp_path, run, gold_dir, "--policy-check",
                  "--policy-out", str(out)) == 0
    assert (tmp_path / "r.report.json").read_text() == plain
    r = json.loads(out.read_text())
    assert set(r["flag_rules"]) and set(r["drop_rules"])
    assert "joint" not in r


def test_joint_set_from_the_command_line(tmp_path):
    run, gold_dir = _write(tmp_path)
    out = tmp_path / "policy.json"
    assert _score(tmp_path, run, gold_dir, "--policy-check",
                  "--policy-out", str(out), "--flag-rules", "nondim_kind",
                  "--drop-rules", "empty_read") == 0
    r = json.loads(out.read_text())
    assert r["joint"]["flag_rules"] == ["nondim_kind"]
    assert r["joint"]["drop_rules"] == ["empty_read"]


def test_unknown_rule_name_is_refused_before_scoring(tmp_path):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--policy-check",
                  "--flag-rules", "no_such_rule") == 1
    assert not (tmp_path / "r.report.json").exists()


def test_reapply_policy_and_policy_check_together_are_refused_before_scoring(
        tmp_path):
    """--reapply-policy re-parses and re-flags the dump under the ACTIVE
    rules before scoring; --policy-check then prices a rule on top of a dump
    that already carries them -- the same "shows a delta near 0, reads as a
    revert" trap policy_report.already_active guards against, one call site
    over. Refused before scoring, like the unknown-rule-name case above."""
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--reapply-policy",
                  "--policy-check") == 1
    assert not (tmp_path / "r.report.json").exists()


def test_reapply_policy_scores_with_the_active_rules_and_says_so(
        tmp_path, monkeypatch):
    from app.pipeline import policy_rules as pr
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ("nondim_kind",))
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", (("empty_read",),))
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--reapply-policy") == 0
    from app.pipeline import conventions as conv
    r = json.loads((tmp_path / "r.report.json").read_text())
    assert r["reapplied_policy"] == {"flag_rules": ["nondim_kind"],
                                     "drop_rules": ["empty_read"],
                                     "conventions": list(conv.ACTIVE),
                                     "table_drop": "b3b-v1",
                                     # the dump predates stored tables
                                     "table_drop_not_measured": 1,
                                     "reparsed": True}
    assert r["taxonomy"].get("false_detection", 0) == 0   # empty read dropped
    assert r["taxonomy"].get("escaped_error", 0) == 0     # gdt row flagged


def test_reapply_counts_documents_whose_tables_were_never_stored(tmp_path):
    """Drop stage 4 needs the page's tables, which only dumps predicted since
    B3b shipped store. A derived price over older dumps silently lacks the
    stage on those documents (the plain-rectangle filter's trap, D1), so the
    report and its digest say how many: 0 once every dump stores them."""
    from app.eval.dump import save_dump
    dumps, golds = _setup()
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--reapply-policy") == 0
    r = json.loads((tmp_path / "r.report.json").read_text())
    assert r["reapplied_policy"]["table_drop_not_measured"] == 1
    d = dumps["D"]
    d.result.table_regions = []
    for p in run.iterdir():
        p.unlink()
    save_dump(d, run)
    assert _score(tmp_path, run, gold_dir, "--reapply-policy") == 0
    r = json.loads((tmp_path / "r.report.json").read_text())
    assert r["reapplied_policy"]["table_drop_not_measured"] == 0
    from app.eval.report import summarize
    from app.eval.models import RunReport
    from app.eval.anon import Anonymizer
    rep = RunReport.model_validate_json((tmp_path / "r.report.json").read_text())
    dg = summarize(rep, Anonymizer.ephemeral())
    assert dg["reapplied_policy"]["table_drop_not_measured"] == 0


def test_no_not_measured_count_when_the_table_stage_is_off(tmp_path, monkeypatch):
    """With the stage off nothing was skipped for lack of tables, so a count
    would describe a stage that never ran: None, not a number."""
    from app.pipeline import tables
    monkeypatch.setattr(tables, "ACTIVE_TABLE_DROP", None)
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--reapply-policy") == 0
    r = json.loads((tmp_path / "r.report.json").read_text())
    assert r["reapplied_policy"]["table_drop"] is None
    assert r["reapplied_policy"]["table_drop_not_measured"] is None


def test_plain_score_records_no_reapplied_policy(tmp_path):
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir) == 0
    r = json.loads((tmp_path / "r.report.json").read_text())
    assert r.get("reapplied_policy") is None


def test_reapply_with_no_rules_and_unchanged_parser_is_identity(
        tmp_path, monkeypatch):
    """The gate: with nothing active, reapplying must reproduce the plain
    score exactly -- otherwise the reconstruction itself moves numbers."""
    from app.pipeline import policy_rules as pr
    monkeypatch.setattr(pr, "ACTIVE_FLAG_RULES", ())
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", ())
    run, gold_dir = _write(tmp_path)
    assert _score(tmp_path, run, gold_dir) == 0
    plain = json.loads((tmp_path / "r.report.json").read_text())
    assert _score(tmp_path, run, gold_dir, "--reapply-policy") == 0
    re = json.loads((tmp_path / "r.report.json").read_text())
    assert re["taxonomy"] == plain["taxonomy"]
    assert re["mean_review_cost"] == plain["mean_review_cost"]
