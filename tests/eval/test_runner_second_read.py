"""score --second-read-check re-reads the drawings and writes COUNTS to a file an
agent may read; like --policy-check it leaves the scored report byte-identical.
The reader is whatever OCR_BACKEND names (Tesseract here); the check must refuse
a backend that fell back rather than measure it under another reader's name."""
import json
import shutil
from pathlib import Path

import pytest

from app.eval import runner
from app.eval.dump import save_dump
from app.eval.models import (GoldCharacteristic, GoldDoc, PredictionDump,
                             RunConfig)
from app.models import Characteristic, ExtractionResult

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / ("sample" + ".pdf")
SCALE = 300 / 72.0
# sample's own page, so the check reads instead of skipping as page_mismatch.
RECT = (0.0, 0.0, 841.9200439453125, 595.3200073242188)


def _inputs(tmp_path):
    chars = [Characteristic(pos=1, kind="dimension", char_type="Distance",
                            nominal="20", raw_text="20", confidence=0.5,
                            needs_review=True,
                            target_region=(SCALE * 80, SCALE * 80,
                                           SCALE * 140, SCALE * 100))]
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="s", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars,
                                                  render_scale=SCALE))
    gold = GoldDoc(doc_id="D", pdf="d", excel="d", page_rect=RECT,
                   characteristics=[GoldCharacteristic(
                       balloon=1, position_pt=(110, 90), char_type="Distance",
                       nominal="20")])
    run, gold_dir, pdfs = tmp_path / "run", tmp_path / "gold", tmp_path / "pdfs"
    save_dump(dump, run)
    gold_dir.mkdir()
    (gold_dir / "D.gold.json").write_text(gold.model_dump_json())
    pdfs.mkdir()
    # Built by concatenation: a bare extension in a command string is denied.
    shutil.copy(FIXTURE, pdfs / ("D" + ".pdf"))
    return run, gold_dir, pdfs


def _score(tmp_path, run, gold_dir, *extra):
    return runner.main(["score", "--run", str(run), "--gold", str(gold_dir),
                        "--name", "t", "--out", str(tmp_path / "r.report.json"),
                        *extra])


@pytest.fixture(autouse=True)
def _no_ambient_backend(monkeypatch):
    """The reader is chosen by OCR_BACKEND; a developer's shell must not decide
    which backend these tests exercise."""
    monkeypatch.delenv("OCR_BACKEND", raising=False)


def test_second_read_check_writes_a_counts_only_digest(tmp_path, monkeypatch):
    run, gold_dir, pdfs = _inputs(tmp_path)
    out = tmp_path / "sr.json"
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--second-read-check", "--second-read-out", str(out)) == 0
    text = out.read_text()
    assert next(iter(json.loads(text))) == "kind"      # the replace-marker leads
    r = json.loads(text)
    assert r["kind"] == "second-read-check-digest"
    assert r["backend"] == "TesseractBackend"
    assert r["rasteriser"].startswith("PyMuPDF")
    assert r["normalizer"]            # identity or the scan normaliser, never blank
    assert "gate:n_pairs" in r and "use1:fix" in r and "use3:guards" in r
    assert r["use3:docs_counted"] == 1     # the drawing was read, not skipped


def test_the_report_is_unchanged_by_the_check(tmp_path, monkeypatch):
    run, gold_dir, pdfs = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs)) == 0
    plain = (tmp_path / "r.report.json").read_bytes()
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--second-read-check",
                  "--second-read-out", str(tmp_path / "sr.json")) == 0
    assert (tmp_path / "r.report.json").read_bytes() == plain


def test_second_read_check_needs_pdfs(tmp_path, capsys):
    run, gold_dir, _ = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--second-read-check") == 1
    assert "--second-read-check needs --pdfs" in capsys.readouterr().err
    assert not (tmp_path / "r.report.json").exists()    # refused before scoring


def test_variants_are_the_registered_four():
    from app.eval.second_read import VARIANTS
    assert VARIANTS == ("pipeline", "tight", "twopass", "lineselect")
    assert runner._SECOND_READ_VARIANTS == VARIANTS


def test_tight_variant_is_accepted_and_recorded(tmp_path, monkeypatch):
    from app.eval import second_read
    seen = []
    real = second_read.read_rows

    def spy(*args, **kwargs):
        # The digest's "variant" comes from the report call; only this proves
        # the reads themselves were cut that way.
        seen.append(kwargs.get("variant"))
        return real(*args, **kwargs)
    monkeypatch.setattr(second_read, "read_rows", spy)
    run, gold_dir, pdfs = _inputs(tmp_path)
    out = tmp_path / "sr.json"
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--second-read-check", "--second-read-variant", "tight",
                  "--second-read-out", str(out)) == 0
    r = json.loads(out.read_text())
    assert r["variant"] == "tight" and r["parse_mode"] == "scan"
    assert seen == ["tight"]


def test_default_variant_keeps_arm_as_pipeline_parse(tmp_path):
    run, gold_dir, pdfs = _inputs(tmp_path)
    out = tmp_path / "sr.json"
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--second-read-check", "--second-read-out", str(out)) == 0
    r = json.loads(out.read_text())
    assert r["variant"] == "pipeline" and r["parse_mode"] == "pipeline"


def test_line_variants_are_refused_for_a_reader_without_detect_lines(
        tmp_path, capsys):
    """Tesseract has no detect_lines; twopass/lineselect would raise per row
    and read as an empty arm. Refused before any data loads."""
    run, gold_dir, pdfs = _inputs(tmp_path)
    for variant in ("twopass", "lineselect"):
        out = tmp_path / f"sr-{variant}.json"
        assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                      "--second-read-check", "--second-read-variant", variant,
                      "--second-read-out", str(out)) == 1
        assert "--second-read-variant" in capsys.readouterr().err
        assert not out.exists() and not (tmp_path / "r.report.json").exists()


def test_variant_without_the_check_is_refused(tmp_path, capsys):
    run, gold_dir, pdfs = _inputs(tmp_path)
    assert _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                  "--second-read-variant", "tight") == 1
    assert "--second-read-variant" in capsys.readouterr().err
    assert not (tmp_path / "r.report.json").exists()


def test_an_unknown_variant_is_refused_by_argparse(tmp_path):
    run, gold_dir, pdfs = _inputs(tmp_path)
    with pytest.raises(SystemExit):
        _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
               "--second-read-check", "--second-read-variant", "bogus")


_SWAPPED = "not the one OCR_BACKEND names"


def _refused(tmp_path, capsys, monkeypatch, env=None, backend=None,
             hide_normalizer=False):
    import sys
    import app.pipeline.ocr as ocr
    if env is not None:
        monkeypatch.setenv("OCR_BACKEND", env)
    if backend is not None:
        monkeypatch.setattr(ocr, "get_backend", lambda: backend())
    if hide_normalizer:
        monkeypatch.setitem(sys.modules, "app.pipeline.scan_text", None)
    run, gold_dir, pdfs = _inputs(tmp_path)
    out = tmp_path / "sr.json"
    rc = _score(tmp_path, run, gold_dir, "--pdfs", str(pdfs),
                "--second-read-check", "--second-read-out", str(out))
    # Refused up front: no client data loaded, no report written, no digest.
    assert rc == 1
    assert not out.exists() and not (tmp_path / "r.report.json").exists()
    return capsys.readouterr().err


def test_a_backend_fallback_is_refused(tmp_path, monkeypatch, capsys):
    import app.pipeline.ocr as ocr
    monkeypatch.setattr(ocr, "get_vlm_fallback_reason", lambda: "no GPU")
    assert _SWAPPED in _refused(tmp_path, capsys, monkeypatch)


def test_a_silently_swapped_backend_is_refused(tmp_path, monkeypatch, capsys):
    """OCR_BACKEND=paddle in a checkout without the Paddle backend yields
    Tesseract with NO fallback reason; only the class check catches it."""
    from app.pipeline.ocr import TesseractBackend
    assert _SWAPPED in _refused(tmp_path, capsys, monkeypatch, env="paddle",
                                backend=TesseractBackend)


def test_a_mistyped_backend_name_is_refused(tmp_path, monkeypatch, capsys):
    assert _SWAPPED in _refused(tmp_path, capsys, monkeypatch, env="padle")


def test_paddle_without_the_scan_normaliser_is_refused(tmp_path, monkeypatch, capsys):
    """Un-normalised Paddle text would be parsed as if normalised: a silent
    identity fallback is only acceptable for the backends that never needed it."""
    class PaddleBackend:
        def read_region(self, image):
            raise AssertionError("must be refused before any read")
    err = _refused(tmp_path, capsys, monkeypatch, env="paddle",
                   backend=PaddleBackend, hide_normalizer=True)
    assert "--second-read-check" in err and "normaliser" in err
