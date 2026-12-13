"""End-to-end on synthetic truth: build corpus -> ingest via CLI -> score a
hand-perturbed prediction set via CLI -> compare a run against itself."""
import json

import pytest

from app.eval.models import (GoldCharacteristic, GoldDoc, PredictionDump,
                             RunConfig, ReviewCostWeights)
from app.eval.dump import save_dump
from app.eval.runner import main, predict_one
from app.eval.synthetic import make_synthetic_doc
from app.models import Characteristic, ExtractionResult

RECORDS = {
    "SYNA": [
        GoldCharacteristic(balloon=1, position_pt=(120.0, 90.0),
                           char_type="Diameter", nominal="20",
                           upper_tol="0,1", lower_tol="-0,1"),
        GoldCharacteristic(balloon=2, position_pt=(340.0, 200.0),
                           char_type="Distance", nominal="5,5"),
    ],
    "SYNB": [
        GoldCharacteristic(balloon=1, position_pt=(200.0, 150.0),
                           char_type="Radius", nominal="2"),
        GoldCharacteristic(balloon=2, position_pt=(600.0, 400.0),
                           char_type="Distance", nominal="8"),
        GoldCharacteristic(balloon=3, position_pt=(800.0, 500.0),
                           char_type="Distance", nominal="12"),
    ],
}
SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)


def _perfect_dump(doc_id, gold: GoldDoc, drop_last=False) -> PredictionDump:
    chars = []
    records = gold.characteristics[:-1] if drop_last else gold.characteristics
    for i, g in enumerate(records, start=1):
        x, y = g.position_pt
        chars.append(Characteristic(
            pos=i, char_type=g.char_type, nominal=g.nominal,
            upper_tol=g.upper_tol, lower_tol=g.lower_tol, raw_text=g.nominal,
            target_region=(SCALE * (x - 15), SCALE * (y - 5),
                           SCALE * (x + 15), SCALE * (y + 5))))
    return PredictionDump(doc_id=doc_id, config=RunConfig(model_id="stub"),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=chars))


def _setup_corpus(root):
    pdfs, excel = root / "pdfs", root / "excel"
    for doc_id, recs in RECORDS.items():
        make_synthetic_doc(recs, root / "raw", doc_id=doc_id)
        pdfs.mkdir(exist_ok=True), excel.mkdir(exist_ok=True)
        (root / "raw" / f"{doc_id}.pdf").rename(pdfs / f"{doc_id}.pdf")
        (root / "raw" / f"{doc_id}.xlsx").rename(excel / f"{doc_id}.xlsx")
    return pdfs, excel


def test_full_pipeline_ingest_score_compare(tmp_path):
    pdfs, excel = _setup_corpus(tmp_path)
    gold_dir, run_dir = tmp_path / "gold", tmp_path / "runs" / "base"

    assert main(["ingest", "--pdfs", str(pdfs), "--excel", str(excel),
                 "--out", str(gold_dir)]) == 0
    gold_files = sorted(gold_dir.glob("*.gold.json"))
    assert [p.name for p in gold_files] == ["SYNA.gold.json", "SYNB.gold.json"]

    for path in gold_files:
        gold = GoldDoc.model_validate_json(path.read_text())
        save_dump(_perfect_dump(gold.doc_id, gold,
                                drop_last=(gold.doc_id == "SYNB")), run_dir)

    report_path = tmp_path / "base.report.json"
    assert main(["score", "--run", str(run_dir), "--gold", str(gold_dir),
                 "--name", "base", "--out", str(report_path)]) == 0
    report = json.loads(report_path.read_text())
    assert report["taxonomy"] == {"correct": 4, "missed": 1}
    assert report["mean_review_cost"] == 5.0      # (0 + 10)/2

    cmp_path = tmp_path / "cmp.json"
    assert main(["compare", str(report_path), str(report_path),
                 "--out", str(cmp_path)]) == 0
    cmp = json.loads(cmp_path.read_text())
    assert cmp["mean_delta"] == 0.0 and cmp["significant"] is False


def test_probe_and_headers_inspection_commands(tmp_path, capsys):
    pdfs, excel = _setup_corpus(tmp_path)
    assert main(["probe", str(pdfs)]) == 0
    lines = [json.loads(l) for l in capsys.readouterr().out.strip().splitlines()]
    assert {l["n_balloons"] for l in lines} == {2, 3}
    assert main(["headers", str(excel)]) == 0
    lines = [json.loads(l) for l in capsys.readouterr().out.strip().splitlines()]
    assert all(l["header_row"] == 1 for l in lines)


def test_probe_and_headers_anonymize_doc_ids_by_default(tmp_path, capsys,
                                                        monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, excel = _setup_corpus(tmp_path)
    assert main(["probe", str(pdfs)]) == 0
    out = capsys.readouterr().out
    assert "SYNA" not in out and "SYNB" not in out
    rows = [json.loads(line) for line in out.strip().splitlines()]
    assert all(len(r["doc"]) == 8 for r in rows)

    assert main(["headers", str(excel)]) == 0
    out = capsys.readouterr().out
    assert "SYNA" not in out and "SYNB" not in out


def test_variants_command_ranks_structurally_atypical_drawings(tmp_path, capsys,
                                                               monkeypatch):
    """The frozen test split must hold the odd drawings so cross-template
    generalization stays visible. Atypicality is derivable from structure —
    no human has to label anything."""
    import fitz
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()

    def _plain(path, pages=1, raster=False):
        doc = fitz.open()
        for _ in range(pages):
            page = doc.new_page(width=600, height=400)
            if raster:
                pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
                pix.clear_with(200)
                page.insert_image(fitz.Rect(10, 10, 200, 200), pixmap=pix)
            else:
                page.insert_text(fitz.Point(50, 50), "12", fontsize=9)
                page.draw_line(fitz.Point(10, 10), fitz.Point(80, 80))
        doc.save(path)
        doc.close()

    _plain(pdfs / "NORMAL_A.pdf")
    _plain(pdfs / "NORMAL_B.pdf")
    _plain(pdfs / "MULTIPAGE.pdf", pages=3)
    _plain(pdfs / "RASTER.pdf", raster=True)

    out = tmp_path / "variants.txt"
    assert main(["variants", "--pdfs", str(pdfs), "--out", str(out),
                 "--limit", "2"]) == 0
    picked = set(out.read_text().split())
    assert picked == {"MULTIPAGE", "RASTER"}

    printed = capsys.readouterr().out
    assert "NORMAL_A" not in printed and "MULTIPAGE" not in printed
    digest = json.loads(printed)
    assert digest["n_docs"] == 4 and digest["n_variants"] == 2


def test_ingest_summary_reports_join_aggregates(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, excel = _setup_corpus(tmp_path)
    assert main(["ingest", "--pdfs", str(pdfs), "--excel", str(excel),
                 "--out", str(tmp_path / "gold"), "--summary"]) == 0
    digest = json.loads(capsys.readouterr().out)
    assert digest["n_docs"] == 2
    assert digest["docs_fully_joined"] == 2
    assert digest["excel_only_total"] == 0
    assert digest["pdf_only_total"] == 0
    assert digest["join_rate"]["min"] == 1.0


def test_probe_summary_aggregates_instead_of_per_doc_lines(tmp_path, capsys,
                                                           monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    assert main(["probe", str(pdfs), "--summary"]) == 0
    digest = json.loads(capsys.readouterr().out)   # one object, not JSONL
    assert digest["n_docs"] == 2
    assert digest["with_balloons"] == 2
    assert digest["with_annotations"] == 0
    assert digest["with_images"] == 0
    assert digest["balloons_per_doc"]["max"] == 3
    assert digest["balloons_per_doc"]["min"] == 2
    assert digest["with_numeric_annotations"] == 0
    assert digest["vector_items_per_doc"]["min"] > 0


def test_headers_summary_groups_sheets_by_schema(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    _, excel = _setup_corpus(tmp_path)
    assert main(["headers", str(excel), "--summary"]) == 0
    digest = json.loads(capsys.readouterr().out)
    assert digest["n_docs"] == 2
    assert digest["with_error"] == 0
    assert digest["header_rows"] == {"1": 2}
    assert len(digest["schemas"]) == 1            # both sheets share a layout
    assert digest["schemas"][0]["docs"] == 2
    assert "Merkmal" in digest["schemas"][0]["headers"]


def test_show_ids_opts_back_into_real_part_numbers(tmp_path, capsys,
                                                   monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    assert main(["probe", str(pdfs), "--show-ids"]) == 0
    assert "SYNA" in capsys.readouterr().out


def test_summary_command_emits_value_free_digest(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, excel = _setup_corpus(tmp_path)
    gold_dir, run_dir = tmp_path / "gold", tmp_path / "runs" / "base"
    assert main(["ingest", "--pdfs", str(pdfs), "--excel", str(excel),
                 "--out", str(gold_dir)]) == 0
    for path in sorted(gold_dir.glob("*.gold.json")):
        gold = GoldDoc.model_validate_json(path.read_text())
        save_dump(_perfect_dump(gold.doc_id, gold,
                                drop_last=(gold.doc_id == "SYNB")), run_dir)
    report_path = tmp_path / "base.report.json"
    assert main(["score", "--run", str(run_dir), "--gold", str(gold_dir),
                 "--name", "base", "--out", str(report_path)]) == 0
    capsys.readouterr()

    assert main(["summary", str(report_path)]) == 0
    out = capsys.readouterr().out
    assert "SYNA" not in out and "SYNB" not in out
    digest = json.loads(out)
    assert digest["n_docs"] == 2
    assert digest["taxonomy"]["missed"] == 1
    assert len(digest["worst_docs"][0]["doc"]) == 8


def test_predict_one_builds_dump_from_stub_backend(tmp_path, monkeypatch):
    from tests.conftest import StubVLMBackend
    from app.pipeline import policy_rules as pr
    # The stub reads below 0.99 confidence, which the phantom drops (2026-10-06)
    # remove unflagged. This test is about building a dump, not about drops, so
    # it pins the stage that predates them.
    monkeypatch.setattr(pr, "ACTIVE_DROP_STAGES", (("contained_duplicate",),))
    from app.pipeline.detect import Detection
    pdfs, _ = _setup_corpus(tmp_path)
    backend = StubVLMBackend(detections=[
        Detection(box=(100, 100, 200, 140), kind="dimension", conf=0.9)])
    dump = predict_one(pdfs / "SYNA.pdf", "SYNA", dpi=300, backend=backend,
                       config=RunConfig(model_id="stub", dpi=300),
                       work_dir=tmp_path / "work")
    assert dump.doc_id == "SYNA"
    assert dump.scale == 300 / 72.0
    assert round(dump.page_rect[2]) == 1191
    assert len(dump.result.characteristics) >= 1


def test_clamped_render_dump_scale_round_trips_a_known_box(tmp_path, monkeypatch):
    """The scale trap. When the pixel budget clamps the render, `predict_one`
    must record the scale actually used. A dump that carries the REQUESTED dpi
    instead looks perfectly healthy while every coordinate in it is wrong — so
    assert a known box survives the round trip back to its true PDF points."""
    import fitz
    import app.pipeline.extract as extract_mod
    from app.eval.dump import to_points
    from app.pipeline.detect import Detection
    from app.pipeline.ocr.base import OcrResult

    PAGE_W, PAGE_H = 600.0, 400.0
    INK = (120.0, 90.0, 180.0, 110.0)        # black rectangle, in PDF points
    pdf = tmp_path / "wide.pdf"
    doc = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    page.draw_rect(fitz.Rect(*INK), color=(0, 0, 0), fill=(0, 0, 0))
    doc.save(pdf)
    doc.close()

    # Make the budget bite without rendering an 80 MP page inside a unit test.
    real_render = extract_mod.render_page
    monkeypatch.setattr(extract_mod, "render_page", lambda *a, **kw: real_render(
        *a, **{**kw, "max_pixels": 300_000}))
    monkeypatch.setenv("VLM_TILE", "4096")   # one tile: tile-local == page space
    monkeypatch.setattr("app.pipeline.boxes.detect_boxes", lambda image: [])
    monkeypatch.setattr("app.pipeline.notes_block.locate_notes_block",
                        lambda image, backend: None)
    monkeypatch.setattr("app.pipeline.marks_block.locate_marks_block",
                        lambda image: None)
    monkeypatch.setattr("app.pipeline.title_block.locate_title_block",
                        lambda image: None)

    class InkBackend:
        """Detects a generous box around the ink, stated as a fraction of the
        page so the stub itself never assumes a resolution. extract() tightens
        it to the ink, so the prediction's geometry IS the black rectangle."""

        def detect_regions(self, image):
            w, h = image.size
            return [Detection(box=(0.15 * w, 0.175 * h, 0.35 * w, 0.325 * h),
                              kind="dimension", conf=0.9)]

        def read_region(self, image):
            return OcrResult(text="20", confidence=0.9)

    dump = predict_one(pdf, "CLAMPED", dpi=300, backend=InkBackend(),
                       config=RunConfig(model_id="stub", dpi=300),
                       work_dir=tmp_path / "work")

    assert dump.scale < 300 / 72.0           # the render really was clamped
    box_pt = to_points(dump.result.characteristics[0].target_region,
                       dump.scale, dump.page_rect)
    # the centre is immune to tighten_to_ink's symmetric 3 px pad
    centre = ((box_pt[0] + box_pt[2]) / 2, (box_pt[1] + box_pt[3]) / 2)
    assert centre == pytest.approx((150.0, 100.0), abs=2.0)
    assert box_pt == pytest.approx(INK, abs=4.0)


def test_score_with_no_gold_dump_overlap_exits_1(tmp_path, capsys):
    pdfs, excel = _setup_corpus(tmp_path)
    gold_dir = tmp_path / "gold"
    assert main(["ingest", "--pdfs", str(pdfs), "--excel", str(excel),
                 "--out", str(gold_dir)]) == 0
    empty_run_dir = tmp_path / "runs" / "empty"
    empty_run_dir.mkdir(parents=True)
    report_path = tmp_path / "empty.report.json"
    rc = main(["score", "--run", str(empty_run_dir), "--gold", str(gold_dir),
              "--name", "empty", "--out", str(report_path)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "ERROR: no documents scored" in err


def mixed_config_run(tmp_path):
    """A run whose two dumps were predicted under different model ids."""
    pdfs, excel = _setup_corpus(tmp_path)
    gold_dir, run_dir = tmp_path / "gold", tmp_path / "runs" / "mixed"
    assert main(["ingest", "--pdfs", str(pdfs), "--excel", str(excel),
                 "--out", str(gold_dir)]) == 0
    for path in sorted(gold_dir.glob("*.gold.json")):
        gold = GoldDoc.model_validate_json(path.read_text())
        dump = _perfect_dump(gold.doc_id, gold)
        if gold.doc_id == "SYNB":
            dump = dump.model_copy(
                update={"config": RunConfig(model_id="other-model")})
        save_dump(dump, run_dir)
    return ["score", "--run", str(run_dir), "--gold", str(gold_dir),
            "--name", "mixed", "--out", str(tmp_path / "mixed.report.json")]


def test_score_mixed_configs_is_refused_with_its_message(tmp_path, capsys):
    """An intentional RunnerError: exit 1 and its own (client-value-free)
    message on stderr, never swallowed by main()'s last-resort catch."""
    capsys.readouterr()
    assert main(mixed_config_run(tmp_path)) == 1
    err = capsys.readouterr().err
    assert "mixed configs in run dir" in err and "other-model" in err
    assert "re-predict the full split with one config" in err
    assert not (tmp_path / "mixed.report.json").exists()


def test_compare_incomparable_runs_exits_1(tmp_path, capsys):
    pdfs, excel = _setup_corpus(tmp_path)
    gold_dir, run_dir = tmp_path / "gold", tmp_path / "runs" / "base"
    assert main(["ingest", "--pdfs", str(pdfs), "--excel", str(excel),
                 "--out", str(gold_dir)]) == 0
    for path in sorted(gold_dir.glob("*.gold.json")):
        gold = GoldDoc.model_validate_json(path.read_text())
        save_dump(_perfect_dump(gold.doc_id, gold), run_dir)

    weights_path = tmp_path / "weights.json"
    weights_path.write_text(ReviewCostWeights(miss=99).model_dump_json())

    report_a = tmp_path / "a.report.json"
    report_b = tmp_path / "b.report.json"
    assert main(["score", "--run", str(run_dir), "--gold", str(gold_dir),
                 "--name", "a", "--out", str(report_a)]) == 0
    assert main(["score", "--run", str(run_dir), "--gold", str(gold_dir),
                 "--name", "b", "--out", str(report_b),
                 "--weights", str(weights_path)]) == 0

    cmp_path = tmp_path / "cmp.json"
    rc = main(["compare", str(report_a), str(report_b), "--out", str(cmp_path)])
    assert rc == 1
    err = capsys.readouterr().err
    assert "NOT COMPARABLE" in err


# --- predict: one bad drawing must not kill a 20-document run ----------------

def _no_model(monkeypatch):
    """_cmd_predict asks for a backend before it looks at any document; these
    tests exercise the orchestration, not the model stack."""
    import app.pipeline.ocr as ocr
    monkeypatch.setattr(ocr, "get_backend", lambda: object())


def _stub_dump(doc_id, config, scale=300 / 72.0) -> PredictionDump:
    return PredictionDump(doc_id=doc_id, config=config, scale=scale,
                          page_rect=RECT,
                          result=ExtractionResult(characteristics=[]))


def _fake_predict(monkeypatch, fn):
    import app.eval.runner as runner_mod
    monkeypatch.setattr(runner_mod, "predict_one", fn)


def test_predict_isolates_a_failing_document_and_carries_on(tmp_path, capsys,
                                                             monkeypatch):
    """The crash that ended the first baseline run took the other 4 documents
    with it. A failure must cost one document, not the run."""
    from PIL import Image
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    run_dir = tmp_path / "runs" / "base"

    def fake(pdf_path, doc_id, dpi, backend, config, work_dir,
             detect_only=False):
        if doc_id == "SYNA":
            raise Image.DecompressionBombError("Image size (598394358 pixels)")
        return _stub_dump(doc_id, config)

    _fake_predict(monkeypatch, fake)
    assert main(["predict", "--pdfs", str(pdfs), "--out", str(run_dir)]) == 0
    assert (run_dir / "SYNB.pred.json").exists()
    assert not (run_dir / "SYNA.pred.json").exists()

    digest = json.loads(capsys.readouterr().out)
    assert digest["predicted"] == 1
    assert digest["failed"] == 1
    assert digest["failures"][0]["error"] == "DecompressionBombError"
    # hashed id, and the exception MESSAGE is dropped: it can carry a file path
    blob = json.dumps(digest)
    assert "SYNA" not in blob and "598394358" not in blob


def test_predict_exits_1_when_every_document_fails(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)

    def fake(pdf_path, doc_id, dpi, backend, config, work_dir,
             detect_only=False):
        raise RuntimeError("model did not load")

    _fake_predict(monkeypatch, fake)
    rc = main(["predict", "--pdfs", str(pdfs), "--out", str(tmp_path / "runs")])
    assert rc == 1                        # nothing was produced: that is a run
    digest = json.loads(capsys.readouterr().out)
    assert digest["predicted"] == 0 and digest["failed"] == 2


def test_predict_resumes_instead_of_recomputing_existing_dumps(tmp_path, capsys,
                                                                monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    run_dir = tmp_path / "runs" / "base"
    calls = []

    def fake(pdf_path, doc_id, dpi, backend, config, work_dir,
             detect_only=False):
        calls.append(doc_id)
        return _stub_dump(doc_id, config)

    _fake_predict(monkeypatch, fake)
    assert main(["predict", "--pdfs", str(pdfs), "--out", str(run_dir)]) == 0
    assert sorted(calls) == ["SYNA", "SYNB"]
    capsys.readouterr()

    calls.clear()
    assert main(["predict", "--pdfs", str(pdfs), "--out", str(run_dir)]) == 0
    assert calls == []                    # the whole point: nothing recomputed
    digest = json.loads(capsys.readouterr().out)
    assert digest["skipped"] == 2 and digest["predicted"] == 0


def test_predict_recomputes_a_dump_left_by_a_different_config(tmp_path, capsys,
                                                               monkeypatch):
    """A dump from another config is not resumable work — `score` refuses to
    mix configs, so reusing it would blend two pipelines into one run."""
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    run_dir = tmp_path / "runs" / "base"
    save_dump(_stub_dump("SYNA", RunConfig(model_id="a-different-model")), run_dir)
    calls = []

    def fake(pdf_path, doc_id, dpi, backend, config, work_dir,
             detect_only=False):
        calls.append(doc_id)
        return _stub_dump(doc_id, config)

    _fake_predict(monkeypatch, fake)
    assert main(["predict", "--pdfs", str(pdfs), "--out", str(run_dir)]) == 0
    assert sorted(calls) == ["SYNA", "SYNB"]
    digest = json.loads(capsys.readouterr().out)
    assert digest["skipped"] == 0


def test_predict_reports_which_documents_had_their_dpi_clamped(tmp_path, capsys,
                                                                monkeypatch):
    """So 'did the misses cluster on the clamped drawings?' is answerable from
    the run log instead of guessed at."""
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)

    def fake(pdf_path, doc_id, dpi, backend, config, work_dir,
             detect_only=False):
        scale = (110 if doc_id == "SYNA" else 300) / 72.0
        return _stub_dump(doc_id, config, scale=scale)

    _fake_predict(monkeypatch, fake)
    assert main(["predict", "--pdfs", str(pdfs),
                 "--out", str(tmp_path / "runs")]) == 0
    out = capsys.readouterr()
    assert "dpi=110" in out.err                    # per-document effective dpi
    digest = json.loads(out.out)
    assert len(digest["clamped_dpi_docs"]) == 1
    assert "SYNA" not in json.dumps(digest)


def test_predict_warns_when_the_doc_ids_are_throwaway(tmp_path, capsys,
                                                      monkeypatch):
    """The GPU container has no persistent salt, so its hashed ids join to
    nothing. Say so in the log instead of letting them look authoritative."""
    import app.eval.anon as anon_mod
    monkeypatch.delenv("SINDRI_DOC_SALT", raising=False)
    monkeypatch.setattr(anon_mod, "DEFAULT_SALT_FILE", tmp_path / "absent-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    _fake_predict(monkeypatch, lambda pdf_path, doc_id, dpi, backend, config,
                  work_dir, detect_only=False: _stub_dump(doc_id, config))

    assert main(["predict", "--pdfs", str(pdfs),
                 "--out", str(tmp_path / "runs" / "base")]) == 0

    err = capsys.readouterr().err
    assert "throwaway" in err.lower()
    assert "runner summary" in err


def test_predict_is_quiet_when_the_salt_is_persistent(tmp_path, capsys,
                                                      monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    _fake_predict(monkeypatch, lambda pdf_path, doc_id, dpi, backend, config,
                  work_dir, detect_only=False: _stub_dump(doc_id, config))

    assert main(["predict", "--pdfs", str(pdfs),
                 "--out", str(tmp_path / "runs" / "base")]) == 0

    assert "throwaway" not in capsys.readouterr().err.lower()


def test_a_hashing_command_refuses_to_mint_a_salt(tmp_path, capsys, monkeypatch):
    """summary prints salted ids; on a machine without the salt file it used
    to mint one silently. It must stop with a fixed sentence and leave no
    file behind."""
    import app.eval.anon as anon_mod
    monkeypatch.delenv("SINDRI_DOC_SALT", raising=False)
    monkeypatch.delenv("SINDRI_ALLOW_NEW_SALT", raising=False)
    absent = tmp_path / "absent-salt"
    monkeypatch.setattr(anon_mod, "DEFAULT_SALT_FILE", absent)
    corpus = tmp_path / "pdfs"
    corpus.mkdir()

    assert main(["probe", str(corpus)]) == 1

    err = capsys.readouterr().err
    assert err.startswith("ERROR: no doc-id salt")
    assert err.count("\n") == 1
    assert not absent.exists()


def test_predict_with_a_throwaway_salt_leaves_no_file(tmp_path, capsys, monkeypatch):
    import app.eval.anon as anon_mod
    monkeypatch.delenv("SINDRI_DOC_SALT", raising=False)
    absent = tmp_path / "absent-salt"
    monkeypatch.setattr(anon_mod, "DEFAULT_SALT_FILE", absent)
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    _fake_predict(monkeypatch, lambda pdf_path, doc_id, dpi, backend, config,
                  work_dir, detect_only=False: _stub_dump(doc_id, config))

    assert main(["predict", "--pdfs", str(pdfs),
                 "--out", str(tmp_path / "runs" / "base")]) == 0

    assert not absent.exists()


# --- predict --docs-file: a hand-picked preview set, never a split -----------

def _recording_predict(monkeypatch, calls):
    def fake(pdf_path, doc_id, dpi, backend, config, work_dir,
             detect_only=False):
        calls.append(doc_id)
        return _stub_dump(doc_id, config)
    _fake_predict(monkeypatch, fake)


def test_predict_docs_file_selects_exactly_the_listed_drawings(tmp_path, capsys,
                                                               monkeypatch):
    """The operator previews a handful of drawings (the client's feedback ones)
    before paying for a full split run. Comments and blank lines are the
    operator's own notes and select nothing."""
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    calls = []
    _recording_predict(monkeypatch, calls)
    ids = tmp_path / "ids.txt"
    ids.write_text("# preview set\n\nSYNB\n   \n")

    assert main(["predict", "--pdfs", str(pdfs), "--docs-file", str(ids),
                 "--out", str(tmp_path / "runs" / "fb")]) == 0

    assert calls == ["SYNB"]
    digest = json.loads(capsys.readouterr().out)
    assert digest["selection"] == "docs-file"
    assert digest["docs_file_ids"] == 1
    assert digest["docs_file_missing"] == 0
    assert digest["n_selected"] == 1


def test_predict_docs_file_reports_a_missing_id_by_count_and_hash_only(
        tmp_path, capsys, monkeypatch):
    """An id with no drawing must not stop the other previews, and its raw
    text never reaches the log: a docs file holds client part numbers."""
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    calls = []
    _recording_predict(monkeypatch, calls)
    ids = tmp_path / "ids.txt"
    ids.write_text("SYNA\nDOC-A\n")

    assert main(["predict", "--pdfs", str(pdfs), "--docs-file", str(ids),
                 "--out", str(tmp_path / "runs" / "fb")]) == 0

    assert calls == ["SYNA"]
    out = capsys.readouterr()
    digest = json.loads(out.out)
    assert digest["docs_file_ids"] == 2
    assert digest["docs_file_missing"] == 1
    assert "DOC-A" not in out.out and "DOC-A" not in out.err
    from app.eval.anon import Anonymizer
    assert Anonymizer()("DOC-A") in out.err


def test_predict_docs_file_and_splits_are_mutually_exclusive(tmp_path, capsys,
                                                             monkeypatch):
    """Two selections at once would leave one silently ignored; the preview
    must never be mistaken for (or quietly narrowed into) a split run."""
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    calls = []
    _recording_predict(monkeypatch, calls)
    ids = tmp_path / "ids.txt"
    ids.write_text("SYNA\n")
    splits = tmp_path / "splits.json"
    splits.write_text("{}")
    run = tmp_path / "runs" / "fb"

    for extra in (["--splits", str(splits)], ["--split", "dev"]):
        rc = main(["predict", "--pdfs", str(pdfs), "--docs-file", str(ids),
                   "--out", str(run), *extra])
        assert rc == 1
        err = capsys.readouterr().err
        assert err == ("ERROR: --docs-file cannot be combined with "
                       "--splits/--split\n")
    assert calls == [] and not run.exists()


def test_predict_docs_file_read_failure_prints_the_type_only(tmp_path, capsys,
                                                             monkeypatch):
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    calls = []
    _recording_predict(monkeypatch, calls)
    absent = tmp_path / "SECRET-PART-ids.txt"

    rc = main(["predict", "--pdfs", str(pdfs), "--docs-file", str(absent),
               "--out", str(tmp_path / "runs" / "fb")])

    assert rc == 1 and calls == []
    err = capsys.readouterr().err
    assert err == ("ERROR: could not read or parse an input file "
                   "(FileNotFoundError)\n")


def test_predict_without_docs_file_still_selects_by_split(tmp_path, capsys,
                                                          monkeypatch):
    """--split's parser default moved to None so an explicit one can be told
    apart; the old reading (dev when --splits is given) must not change."""
    monkeypatch.setenv("SINDRI_DOC_SALT", "test-salt")
    pdfs, _ = _setup_corpus(tmp_path)
    _no_model(monkeypatch)
    calls = []
    _recording_predict(monkeypatch, calls)
    from app.eval.splits import SCHEMA_VERSION
    splits = tmp_path / "splits.json"
    splits.write_text(json.dumps({"schema_version": SCHEMA_VERSION,
                                  "train": ["SYNA"], "dev": ["SYNB"],
                                  "test": []}))

    assert main(["predict", "--pdfs", str(pdfs), "--splits", str(splits),
                 "--out", str(tmp_path / "runs" / "dev")]) == 0
    assert calls == ["SYNB"]
    digest = json.loads(capsys.readouterr().out)
    assert digest["selection"] == "split"
