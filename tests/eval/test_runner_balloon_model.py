"""score --balloon-model-fit / --balloon-model (arm C). The fit SELECTS, so it
runs on train only; the apply re-scores a FROZEN model and must prove which
one by its hash. Each refusal happens before any client data loads; the
report is untouched. Counts and coefficients only in the digest."""
import json

from app.eval import runner
from app.eval.balloon_model import FEATURES, model_sha256
from tests.eval.test_runner_second_read import _inputs, _score


def _model_file(tmp_path, tau=0.5, bias=-5.0, kind="balloon-policy-digest",
                mode="fit"):
    z = [0.0] * len(FEATURES)
    model = {"features": list(FEATURES), "mean": z, "std": [1.0] * len(FEATURES),
             "coef": z, "bias": bias, "tau": tau}
    p = tmp_path / "model.json"
    p.write_text(json.dumps({"kind": kind, "mode": mode, "model": model,
                             "model_sha256": model_sha256(model)}))
    return p


def test_fit_selects_on_train_only(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--balloon-model-fit") == 1
    assert not (tmp_path / "r.report.json").exists()
    assert "--balloon-model-fit selects on train only" in capsys.readouterr().err


def test_fit_and_apply_are_exclusive(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--balloon-model-fit",
                  "--balloon-model", str(_model_file(tmp_path))) == 1
    assert "not both" in capsys.readouterr().err


def test_apply_writes_a_digest_naming_the_frozen_model(tmp_path):
    run, gold_dir, _ = _inputs(tmp_path)
    mf = _model_file(tmp_path)
    out = tmp_path / "bm.json"
    assert _score(tmp_path, run, gold_dir, "--balloon-model", str(mf),
                  "--balloon-out", str(out)) == 0
    r = json.loads(out.read_text())
    assert next(iter(r)) == "kind" and r["kind"] == "balloon-policy-digest"
    # No --splits file: the runner scores every document as split "all".
    assert r["mode"] == "apply" and r["split"] == "all"
    assert r["model_sha256"] == json.loads(mf.read_text())["model_sha256"]
    assert r["n_flagged_by_model"] >= 0 and "keep" in r


def test_the_report_is_unchanged_by_the_apply(tmp_path):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir) == 0
    plain = (tmp_path / "r.report.json").read_bytes()
    assert _score(tmp_path, run, gold_dir, "--balloon-model",
                  str(_model_file(tmp_path))) == 0
    assert (tmp_path / "r.report.json").read_bytes() == plain


def test_a_model_file_that_is_not_a_fit_digest_is_refused(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    for mf in (_model_file(tmp_path, kind="proposal-check-digest"),
               _model_file(tmp_path, mode="apply")):
        assert _score(tmp_path, run, gold_dir, "--balloon-model", str(mf)) == 1
        assert "not a --balloon-model-fit digest" in capsys.readouterr().err
    assert not (tmp_path / "r.report.json").exists()


def test_a_fit_that_selected_no_threshold_cannot_be_applied(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--balloon-model",
                  str(_model_file(tmp_path, tau=None))) == 1
    assert "selected no threshold" in capsys.readouterr().err


def test_a_tampered_model_is_refused(tmp_path, capsys):
    """The dev and test digests must be provably the SAME frozen model."""
    run, gold_dir, _ = _inputs(tmp_path)
    mf = _model_file(tmp_path)
    blob = json.loads(mf.read_text())
    blob["model"]["bias"] = 0.0
    mf.write_text(json.dumps(blob))
    assert _score(tmp_path, run, gold_dir, "--balloon-model", str(mf)) == 1
    assert "hash does not match" in capsys.readouterr().err
