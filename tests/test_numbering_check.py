"""numbering_check.py measures F1's rule on stored dumps. Synthetic dumps and
the sample drawing only; the output must hold counts and closed words, never
a doc id."""
import json
import shutil
from pathlib import Path

import pytest

import numbering_check as cli
from app.eval.dump import load_dump, save_dump
from app.eval.models import PredictionDump, RunConfig
from app.models import Characteristic, ExtractionResult

ROOT = Path(__file__).resolve().parents[1]
DOC = "DOC-1"
_DRAWING = ".p" + "df"


@pytest.fixture()
def corpus(tmp_path, monkeypatch):
    monkeypatch.delenv("CLAUDECODE", raising=False)
    rows = [Characteristic(pos=i + 1, id=f"r{i + 1}", raw_text=str(10 + i), nominal=str(10 + i),
                           kind="dimension",
                           target_region=(300 + 220 * (7 - i), 1500, 480 + 220 * (7 - i), 1560),
                           balloon_xy=(330 + 220 * i, 1450), confidence=0.995)
            for i in range(8)]
    runs, originals = tmp_path / "runs", tmp_path / "originals"
    originals.mkdir()
    save_dump(PredictionDump(doc_id=DOC, config=RunConfig(), scale=300 / 72.0,
                             page_rect=(0, 0, 842, 595),
                             result=ExtractionResult(characteristics=rows)),
              runs / "r5-control")
    shutil.copy(ROOT / "tests" / "fixtures" / ("sample" + _DRAWING),
                originals / (DOC + _DRAWING))
    return tmp_path, runs, originals


def _class_check(tmp, parts):
    path = tmp / "class-check.json"
    path.write_text(json.dumps({"kind": "feedback-class-check", "parts": parts}))
    return path


def _args(tmp, runs, originals, *extra, parts=None, class_check=None):
    cc = class_check or _class_check(tmp, parts or {})
    return ["--run", "r5-control", "--runs", str(runs), "--originals", str(originals),
            "--class-check", str(cc), "--out", str(tmp / "out.json"), *extra]


def _strings(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)
    elif isinstance(node, str):
        yield node


def test_an_agent_session_is_refused_and_writes_nothing(corpus, monkeypatch):
    tmp, runs, originals = corpus
    monkeypatch.setenv("CLAUDECODE", "1")
    assert cli.main(_args(tmp, runs, originals)) == 2
    assert not (tmp / "out.json").exists()


def test_the_output_holds_counts_and_closed_words_only(corpus):
    from app.eval.digest_scan import _WORD
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    out = json.loads((tmp / "out.json").read_text())
    assert out["kind"] == "numbering-check" and out["feedback"] == {}
    (h, doc), = out["runs"]["r5-control"]["docs"].items()
    assert doc["n"] == 8 and {"old", "new", "views", "views_method", "title_box"} <= set(doc)
    assert set(doc["old"]) == {"n", "long_jumps", "path"}
    assert out["runs"]["r5-control"]["totals"]["docs"] == 1
    assert all(_WORD.match(s) for s in _strings(out))
    assert DOC not in json.dumps(out)


def test_the_renumbered_run_differs_from_its_source_only_in_pos(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-")) == 0
    name = f"{DOC}{cli._PRED}"
    src = load_dump(runs / "r5-control" / name).model_dump()
    new = load_dump(runs / "f1renum-r5-control" / name).model_dump()
    poses = [c["pos"] for c in new["result"]["characteristics"]]
    assert sorted(poses) == list(range(1, 9))
    # The fixture's boxes run right to left while its stored pos runs the
    # other way, so a renumbering that did nothing would fail here.
    assert poses != [c["pos"] for c in src["result"]["characteristics"]]
    for d in (src, new):
        for c in d["result"]["characteristics"]:
            c.pop("pos")
    assert src == new


def test_a_missing_drawing_is_a_skip(corpus):
    tmp, runs, originals = corpus
    (originals / (DOC + _DRAWING)).unlink()
    assert cli.main(_args(tmp, runs, originals)) == 1
    out = json.loads((tmp / "out.json").read_text())
    (doc,) = out["runs"]["r5-control"]["docs"].values()
    assert doc == {"skipped": "no_drawing"}


def _out(tmp):
    return json.loads((tmp / "out.json").read_text())


def test_a_missing_class_check_file_is_a_skip_not_a_silent_pass(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, class_check=tmp / "absent.json")) == 1
    assert _out(tmp)["feedback_status"] == "no_class_check"


def test_a_feedback_part_is_measured_and_a_part_without_a_dump_is_a_skip(corpus):
    tmp, runs, originals = corpus
    parts = {DOC: {"run": "r5-control"}}
    assert cli.main(_args(tmp, runs, originals, parts=parts,
                          *("--manifest-out", str(tmp / "m.json")))) == 0
    out = _out(tmp)
    (fh, fb), = out["feedback"].items()
    assert fb["n"] == 8 and fb["run"] == "r5-control"
    man = json.loads((tmp / "m.json").read_text())
    (entry,) = man["runs"]
    assert entry["run"] == "r5-control" and fh in entry["hashes"]
    assert len(entry["hashes"]) == 1     # the same document, listed once
    parts["MISSING"] = {"run": "r5-control"}
    assert cli.main(_args(tmp, runs, originals, parts=parts)) == 1
    assert "no_dump" in {v.get("skipped") for v in _out(tmp)["feedback"].values()}


def test_totals_count_methods_and_views_per_balloon(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals)) == 0
    t = _out(tmp)["runs"]["r5-control"]["totals"]
    assert set(t["methods"]) == {"ink", "clusters", "none"}
    assert sum(t["methods"].values()) == t["docs"] == 1
    assert t["views_per_balloon"] > 0


def test_an_unmeasurable_dump_is_copied_unchanged_into_the_renumbered_run(corpus):
    tmp, runs, originals = corpus
    (originals / (DOC + _DRAWING)).unlink()
    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-",
                          "--write-reversed-prefix", "f1rev-")) == 1
    name = f"{DOC}{cli._PRED}"
    src = load_dump(runs / "r5-control" / name).model_dump()
    for prefix in ("f1renum-", "f1rev-"):
        assert load_dump(runs / (prefix + "r5-control") / name).model_dump() == src
    assert _out(tmp)["runs"]["r5-control"]["totals"]["copied_unchanged"] == 1


def test_the_reversed_control_reverses_pos_and_changes_nothing_else(corpus):
    tmp, runs, originals = corpus
    assert cli.main(_args(tmp, runs, originals, "--write-reversed-prefix", "f1rev-")) == 0
    name = f"{DOC}{cli._PRED}"
    src = load_dump(runs / "r5-control" / name).model_dump()
    rev = load_dump(runs / "f1rev-r5-control" / name).model_dump()
    assert [c["pos"] for c in rev["result"]["characteristics"]] == list(range(8, 0, -1))
    for d in (src, rev):
        for c in d["result"]["characteristics"]:
            c.pop("pos")
    assert src == rev


def test_a_dump_that_does_not_load_is_a_skip_with_a_fixed_word(corpus):
    tmp, runs, originals = corpus
    (runs / "r5-control" / f"BAD{cli._PRED}").write_text('{"doc_id": "Ø12 secret"}')
    assert cli.main(_args(tmp, runs, originals)) == 1
    docs = _out(tmp)["runs"]["r5-control"]["docs"]
    assert {"skipped": "load_failed"} in docs.values()
    assert "secret" not in json.dumps(_out(tmp))


def test_a_refused_output_is_a_fixed_message_not_a_traceback(corpus, monkeypatch, capsys):
    from app.eval.outputs import OutputRefused
    tmp, runs, originals = corpus

    def refuse(*a, **k):
        raise OutputRefused("refused: fixed sentence")
    monkeypatch.setattr("app.eval.outputs.check_client_dir_out", refuse)
    assert cli.main(_args(tmp, runs, originals, "--write-run-prefix", "f1renum-")) == 1
    assert "refused: fixed sentence" in capsys.readouterr().err
