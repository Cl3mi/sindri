"""read_rows: every scored row's crop rebuilt the way extract.py read it, with
the DUMP's crop knobs (a pad-6 dump must not be re-read at today's 24)."""
from app.eval.models import PredictionDump, RunConfig
from app.eval.second_read import crop_env, read_rows
from app.models import Characteristic, ExtractionResult
from app.pipeline.ocr.base import OcrResult

SCALE = 150 / 72.0


class Recorder:
    def __init__(self, text="21", fail=False):
        self.sizes, self.text, self.fail = [], text, fail

    def read_region(self, image):
        self.sizes.append(image.size)
        if self.fail:
            raise RuntimeError("boom")
        return OcrResult(text=self.text, confidence=0.9)


def _dump(rows, extra=None, scale=SCALE):
    return PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=150,
                                                       extra=extra or {}),
                          scale=scale, page_rect=(0, 0, 842, 595),
                          result=ExtractionResult(characteristics=rows, render_scale=scale))


def test_crop_env_uses_the_frozen_baseline_when_the_dump_recorded_nothing():
    assert crop_env({}) == {"SINDRI_CROP_PAD": 6, "SINDRI_CROP_MIN_H": 40,
                            "SINDRI_CROP_MAX_UPSCALE": 3.0}
    env = crop_env({"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0,
                    "crop_pad_tall": 48, "crop_tall_h": 120})
    assert env["SINDRI_CROP_PAD"] == 24 and env["SINDRI_CROP_PAD_TALL"] == 48


def test_reads_each_scored_row_with_the_dumps_pad(sample_pdf):
    box = (200.0, 200.0, 300.0, 240.0)       # 100 x 40 px, horizontal
    rows = [Characteristic(pos=1, target_region=box, kind="dimension"),
            Characteristic(pos=2, target_region=None, kind="dimension")]
    rec = Recorder()
    reads, status = read_rows(_dump(rows, extra={}), sample_pdf, rec)
    assert status == "ok" and set(reads) == {1}
    assert reads[1].text == "21" and not reads[1].error
    assert rec.sizes == [(100 + 2 * 6, 40 + 2 * 6)]     # baseline pad 6, not 24


def test_a_vertical_box_is_read_at_both_rotations(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 240.0, 320.0), kind="dimension")]
    rec = Recorder()
    read_rows(_dump(rows, extra={"crop_pad": 24, "crop_min_h": 40, "crop_max_upscale": 3.0}),
              sample_pdf, rec)
    assert len(rec.sizes) == 2


def test_a_raising_reader_is_counted_not_hidden(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Recorder(fail=True))
    assert reads[1].error and reads[1].text == ""


def test_a_scale_mismatch_skips_the_document(sample_pdf):
    """The stored boxes are pixels at the dump's scale; a page that no longer
    renders at that scale would compare boxes in the wrong frame."""
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    d = _dump(rows)
    d.result.render_scale = None
    d.scale = 1e9          # an impossible scale: render_page clamps it to its pixel budget
    reads, status = read_rows(d, sample_pdf, Recorder())
    assert status == "scale_mismatch" and reads == {}


def test_normalizer_is_applied(sample_pdf):
    rows = [Characteristic(pos=1, target_region=(200.0, 200.0, 300.0, 240.0), kind="dimension")]
    reads, _ = read_rows(_dump(rows), sample_pdf, Recorder(text="∅5"),
                         normalize=lambda t: t.replace("∅", "Ø"))
    assert reads[1].text == "Ø5"
