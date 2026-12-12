"""The CLI opens client drawings, so an agent session is refused before any
argument is read (second line behind the Bash guard, as read_feedback.py)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import feedback_class_check as cli
from app.models import Characteristic

_PRED, _DRAWING = cli._PRED, cli._DRAWING

TABLE = """# Feedback

| Pos | Merkmal | Nennmaß | O-TOL | U-TOL | yellow | Excel G | PDF verdict | PDF remark(s) | method |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Distance | 20 |  |  |  |  |  |  |  |
| 2 | Distance | 4 |  |  |  |  | discard |  | cross |
"""
MARKS = {"links": [{"id": "l1", "balloon_pos": [2], "method": "cross",
                    "verdict": "discard"}]}


def _char(pos, raw, nominal, suggested=False):
    return Characteristic(pos=pos, kind="dimension", raw_text=raw,
                          char_type="Distance", nominal=nominal,
                          target_region=(0, 0, 1, 1), suggested=suggested)


def test_an_agent_session_is_refused(monkeypatch, capsys):
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli.main(["--manifest", "/nonexistent"]) == 2
    assert "operator tool" in capsys.readouterr().err


def test_the_default_output_is_git_ignored_feedback_out():
    assert cli.DEFAULT_OUT.parts[-2:] == ("out", "class-check.json")
    assert "feedback" in cli.DEFAULT_OUT.parts
    if shutil.which("git") is None:
        pytest.skip("git not installed")
    r = subprocess.run(["git", "check-ignore", "-q", str(cli.DEFAULT_OUT)],
                       cwd=cli.REPO)
    assert r.returncode == 0, "feedback/out must stay git-ignored"


def test_importing_the_module_needs_no_client_root_and_opens_nothing():
    """The heavy imports and the client root are touched only inside main()."""
    repo = Path(cli.__file__).resolve().parent
    code = ("import sys, os; os.environ.pop('SINDRI_CLIENT_ROOT', None); "
            "import feedback_class_check as m; "
            "assert 'export_share' not in sys.modules; "
            "assert 'app.eval.feedback_class' not in sys.modules")
    r = subprocess.run([sys.executable, "-c", code], cwd=repo,
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Two run dirs, two parts, and fakes for the dump loader and the
    renderer, so no drawing is opened."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    runs, originals, marks = tmp_path / "runs", tmp_path / "orig", tmp_path / "m"
    for d in (runs / "r1", runs / "r2", originals, marks):
        d.mkdir(parents=True)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"runs": [{"run": "r1", "hashes": []},
                                             {"run": "r2", "hashes": []}]}))
    # "good" has its dump in the SECOND run dir; "bad" in the first.
    for part, run, table in (("good", "r2", TABLE),
                             ("bad", "r1", TABLE.replace("| 20 |", "| 21 |"))):
        (runs / run / f"{part}{_PRED}").write_text("{}")
        (originals / f"{part}{_DRAWING}").write_text("x")
        (marks / f"{part}.marks.json").write_text(json.dumps(MARKS))
        (marks / f"{part}.table.md").write_text(table)

    seen = {}
    dump = SimpleNamespace(scale=2.0, result=SimpleNamespace(
        render_scale=None, characteristics=[
            _char(1, "20", "20"), _char(2, "4x", "4"),
            _char(9, "zz", "9", suggested=True)]))

    def fake_load(path):
        seen.setdefault("dumps", []).append(Path(path))
        return dump

    def fake_refresh(rows, drawing, scale, drop_boxed=True, rule="v4",
                     drop_tables=True):
        seen["rows"], seen["scale"], seen["drop_boxed"] = rows, scale, drop_boxed
        seen["rule"], seen["drop_tables"] = rule, drop_tables
        return rows, 0

    monkeypatch.setattr("app.eval.dump.load_dump", fake_load)
    monkeypatch.setattr("export_share.refresh_rows", fake_refresh)
    args = ["--manifest", str(manifest), "--runs", str(runs),
            "--originals", str(originals), "--marks", str(marks),
            "--out", str(tmp_path / "deep" / "out.json")]
    return SimpleNamespace(args=args, seen=seen, out=tmp_path / "deep" / "out.json",
                           marks=marks)


def test_main_measures_a_part_and_flags_one_that_does_not_reproduce(world, capsys):
    assert cli.main(world.args) == 1            # "bad" is not measured
    out = capsys.readouterr().out
    assert "NOT MEASURED" in out
    res = json.loads(world.out.read_text())      # parent dir was created
    assert res["parts"]["bad"] == {"measured": False, "mismatch": 1, "run": "r1"}
    good = res["parts"]["good"]
    assert good["measured"] and good["n_rows"] == 2   # suggested row filtered
    assert good["rules"]["count_multiplier"]["hit_crossed"] == 1
    # dump lookup searched both run dirs
    assert {p.parent.name for p in world.seen["dumps"]} == {"r1", "r2"}
    assert world.seen["drop_boxed"] is True and world.seen["scale"] == 2.0


def test_rows_are_numbered_as_the_client_s_export_was(world):
    """The client crossed balloons BY NUMBER on round-1 exports, which were
    numbered by the pre-F1 banded order. Refreshing by the shipped rule
    renumbers every row, so no part could ever reproduce the client's table
    again (every run since F1 would report NOT MEASURED)."""
    cli.main(world.args)
    assert world.seen["rule"] == "banded"


def test_rows_keep_their_table_balloons_as_the_client_s_export_did(world):
    """Round-1 exports predate B3b (drop stage 4), so they ballooned table
    cells; trays them now would shift every later number and no part could
    reproduce the client's table."""
    cli.main(world.args)
    assert world.seen["drop_tables"] is False


def test_a_dump_predicted_with_the_table_stage_is_warned_about(world, monkeypatch,
                                                               capsys):
    """drop_tables=False reproduces the export only on a pre-B3b dump; one
    predicted with stage 4 already holds its table rows in the tray."""
    import app.eval.dump as dump_mod
    real = dump_mod.load_dump

    def with_stage(path):
        d = real(path)          # the fixture's fake dump
        d.config = SimpleNamespace(extra={"table_drop": "b3b-v1"})
        return d
    monkeypatch.setattr(dump_mod, "load_dump", with_stage)
    cli.main(world.args)
    err = capsys.readouterr().err
    assert "WARN" in err and "already in the tray" in err


def test_main_exits_zero_when_every_part_is_measured(world):
    (world.marks / "bad.marks.json").unlink()
    assert cli.main(world.args) == 0
    assert json.loads(world.out.read_text())["parts"]["good"]["measured"]


def test_keep_boxed_reaches_refresh_rows(world):
    cli.main([*world.args, "--keep-boxed"])
    assert world.seen["drop_boxed"] is False


def test_no_client_root_is_refused(world, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_client_root", lambda: None)
    args = [a for a in world.args]
    i = args.index("--runs")
    del args[i:i + 2]                            # fall back to the root lookup
    assert cli.main(args) == 2
    assert "no client root" in capsys.readouterr().err


def _without_manifest(args):
    i = args.index("--manifest")
    return args[:i] + args[i + 2:]


def test_without_a_manifest_every_run_dir_is_searched(world):
    """The share manifest is not kept on every machine (2026-11-28: it was
    missing on the operator's), so the default searches every run dir."""
    assert cli.main(_without_manifest(world.args)) == 1
    good = json.loads(world.out.read_text())["parts"]["good"]
    assert good["measured"] and good["run"] == "r2"


def test_the_first_run_that_reproduces_the_export_is_used(world, monkeypatch):
    """A part can have dumps in several runs; only the one the export was made
    from reproduces the client's table, and that one must be chosen -- a run
    that does not reproduce it is not evidence about the client's numbering."""
    (world.marks / "bad.marks.json").unlink()
    runs = Path(world.args[world.args.index("--runs") + 1])
    (runs / "r1" / f"good{_PRED}").write_text("{}")   # an older, different run
    stale = SimpleNamespace(scale=2.0, result=SimpleNamespace(
        render_scale=None, characteristics=[_char(1, "21", "21"),
                                            _char(2, "4x", "4")]))
    real = __import__("app.eval.dump", fromlist=["load_dump"]).load_dump
    monkeypatch.setattr("app.eval.dump.load_dump",
                        lambda p: stale if Path(p).parent.name == "r1" else real(p))
    assert cli.main(_without_manifest(world.args)) == 0
    good = json.loads(world.out.read_text())["parts"]["good"]
    assert good["measured"] and good["run"] == "r2"


def test_run_restricts_the_search(world):
    args = _without_manifest(world.args) + ["--run", "r1"]
    assert cli.main(args) == 1
    err_parts = json.loads(world.out.read_text())["parts"]
    assert "good" not in err_parts              # its only dump is in r2: skipped


def test_a_part_with_no_dump_is_skipped_and_exits_one(world, capsys):
    (world.marks / "bad.marks.json").unlink()
    for d in Path(world.args[world.args.index("--runs") + 1]).glob("r*/good*"):
        d.unlink()
    assert cli.main(world.args) == 1
    assert "SKIP good" in capsys.readouterr().err
