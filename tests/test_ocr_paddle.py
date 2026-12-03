"""PaddleOCR as an experimental alternative to Tesseract for the CPU path (the
grading frontend's scan tool reads through it when no GPU backend is active).

The engine is injected, so none of this needs paddle installed or any weights:
the doubles return the shape PaddleOCR 3.x's `predict()` yields (a list with one
dict per image holding parallel `rec_texts` / `rec_scores` / `rec_boxes`)."""
import sys

import pytest
from PIL import Image

import app.pipeline.ocr as ocr
from app.pipeline.ocr import (
    PaddleBackend, TesseractBackend, backend_status, get_backend,
    get_vlm_fallback_reason,
)


class _Engine:
    def __init__(self, texts, scores, boxes):
        self._page = {"rec_texts": texts, "rec_scores": scores,
                      "rec_boxes": boxes}
        self.seen = []

    def predict(self, arr):
        self.seen.append(arr)
        return [self._page]


def _img():
    return Image.new("RGB", (120, 40), "white")


def test_reads_text_and_mean_confidence():
    eng = _Engine(["12,5", "+0.1"], [0.9, 0.7],
                  [[0, 0, 40, 20], [50, 0, 90, 20]])
    r = PaddleBackend(engine=eng).read_region(_img())
    assert r.text == "12,5 +0.1"
    assert r.confidence == pytest.approx(0.8)


def test_passes_the_crop_to_the_engine_as_an_rgb_array():
    eng = _Engine([], [], [])
    PaddleBackend(engine=eng).read_region(_img())
    assert eng.seen[0].shape == (40, 120, 3)


def test_the_engine_is_built_without_mkldnn(monkeypatch):
    """Root cause of "every scan is empty" (2026-12-03): with Paddle 3.3's
    default oneDNN path, EVERY predict() raised `ConvertPirAttribute2Runtime
    Attribute not support [pir::ArrayAttribute<pir::DoubleAttribute>]` on this
    CPU, and rotation_read turned the exception into an empty read. PaddleOCR's
    own switch for it is enable_mkldnn=False, which runs the plain executor."""
    import types
    seen = {}

    class FakePaddleOCR:
        def __init__(self, **kw):
            seen.update(kw)

    mod = types.ModuleType("paddleocr")
    mod.PaddleOCR = FakePaddleOCR
    monkeypatch.setitem(sys.modules, "paddleocr", mod)
    from app.pipeline.ocr.paddle_backend import _build_engine
    _build_engine()
    assert seen["enable_mkldnn"] is False


def test_an_empty_read_says_so_on_stderr_without_printing_values(capsys):
    """An empty read is the failure the operator reported; it must be
    diagnosable from the server log. Counts only: what the drawing says is
    client data (CLAUDE.md §1) and stays out unless SINDRI_PADDLE_DEBUG asks."""
    PaddleBackend(engine=_Engine([], [], [])).read_region(_img())
    err = capsys.readouterr().err
    assert "paddle" in err and "0 text" in err and "120x40" in err


def test_debug_flag_also_prints_what_was_read(monkeypatch, capsys):
    monkeypatch.setenv("SINDRI_PADDLE_DEBUG", "1")
    PaddleBackend(engine=_Engine(["12,5"], [0.9], [[0, 0, 40, 20]])).read_region(_img())
    assert "12,5" in capsys.readouterr().err


def test_orders_lines_top_to_bottom_then_left_to_right():
    """Paddle returns detections in no promised order; a stacked tolerance
    ('12' over '+0.1') must read nominal-first or the parser mis-assigns it."""
    eng = _Engine(["-0.2", "+0.1", "12"], [0.9, 0.9, 0.9],
                  [[50, 40, 90, 60], [50, 20, 90, 38], [0, 0, 40, 18]])
    r = PaddleBackend(engine=eng).read_region(_img())
    assert r.text == "12 +0.1 -0.2"


def test_same_line_boxes_with_slight_vertical_jitter_sort_by_x():
    eng = _Engine(["b", "a"], [0.9, 0.9],
                  [[60, 2, 90, 22], [0, 0, 40, 20]])
    assert PaddleBackend(engine=eng).read_region(_img()).text == "a b"


def test_nothing_detected_is_an_empty_zero_confidence_read():
    r = PaddleBackend(engine=_Engine([], [], [])).read_region(_img())
    assert (r.text, r.confidence) == ("", 0.0)


def test_blank_strings_are_dropped_and_do_not_count_toward_confidence():
    eng = _Engine(["  ", "7"], [0.1, 0.5], [[0, 0, 5, 5], [10, 0, 20, 10]])
    r = PaddleBackend(engine=eng).read_region(_img())
    assert r.text == "7"
    assert r.confidence == pytest.approx(0.5)


def test_confidence_is_clamped_to_unit_interval_and_never_nan():
    """Same rule as every model-derived float here (CLAUDE.md §5, NaN trap): a
    NaN would dodge the `<` low-confidence flag and ship silently."""
    eng = _Engine(["1", "2"], [float("nan"), 1.7], [[0, 0, 5, 5], [10, 0, 15, 5]])
    r = PaddleBackend(engine=eng).read_region(_img())
    assert 0.0 <= r.confidence <= 1.0


def test_importing_the_backend_imports_no_paddle():
    """The main image has no paddle; the API process imports app.pipeline.ocr
    on every host, so the engine may only be built on first read."""
    assert "paddleocr" not in sys.modules
    assert "paddle" not in sys.modules


# --- selection ---------------------------------------------------------------

def test_paddle_is_selected_by_its_own_name(monkeypatch):
    monkeypatch.setenv("OCR_BACKEND", "paddle")
    monkeypatch.setattr(ocr, "_paddle_factory", lambda: "PADDLE-BACKEND")
    assert get_backend() == "PADDLE-BACKEND"
    assert get_vlm_fallback_reason() is None


def test_paddle_needs_no_gpu(monkeypatch):
    monkeypatch.setenv("OCR_BACKEND", "paddle")
    monkeypatch.setattr(ocr, "_gpu_available", lambda: False)
    monkeypatch.setattr(ocr, "_paddle_factory", lambda: "PADDLE-BACKEND")
    assert get_backend() == "PADDLE-BACKEND"


def test_a_paddle_that_cannot_load_falls_back_loudly(monkeypatch):
    monkeypatch.setenv("OCR_BACKEND", "paddle")

    def boom():
        raise ImportError("No module named 'paddleocr'")
    monkeypatch.setattr(ocr, "_paddle_factory", boom)

    assert isinstance(get_backend(), TesseractBackend)
    reason = get_vlm_fallback_reason()
    assert "OCR_BACKEND=paddle" in reason and "paddleocr" in reason
    assert backend_status()["vlm_fallback_reason"] == reason


def test_the_default_is_still_tesseract(monkeypatch):
    monkeypatch.delenv("OCR_BACKEND", raising=False)
    monkeypatch.setattr(ocr, "_paddle_factory",
                        lambda: pytest.fail("paddle must be opt-in"))
    assert isinstance(get_backend(), TesseractBackend)


def test_rotation_search_works_with_the_paddle_backend():
    """read_best_rotation only needs `read_region`; pin that it does not
    assume Tesseract."""
    from app.pipeline.rotation_read import read_best_rotation
    eng = _Engine(["120", "+0.1"], [0.95, 0.95],
                  [[0, 0, 40, 20], [50, 0, 90, 20]])
    read = read_best_rotation(PaddleBackend(engine=eng), _img())
    assert "120" in read.text


# --- diagnosing "every scan is empty" (2026-12-03) ---------------------------
# rotation_read._read turns ANY backend exception into an empty read, so a
# Paddle that raises looks exactly like a Paddle that finds nothing: a 200 and
# an empty row, no traceback. The backend therefore logs the failure itself,
# then re-raises so that contract (a failing reader is an empty read) is kept.

class _Boom:
    def predict(self, arr):
        raise RuntimeError("inference engine fell over")


def test_a_failing_engine_is_logged_with_its_type_and_still_raises(capsys):
    with pytest.raises(RuntimeError):
        PaddleBackend(engine=_Boom()).read_region(_img())
    err = capsys.readouterr().err
    assert "paddle" in err and "RuntimeError" in err
    assert "inference engine fell over" in err


def test_rotation_search_still_treats_the_failure_as_an_empty_read(capsys):
    from app.pipeline.rotation_read import read_best_rotation
    read = read_best_rotation(PaddleBackend(engine=_Boom()), _img())
    assert read.text == "" and read.confidence == 0.0
    assert "RuntimeError" in capsys.readouterr().err      # ...but no longer silently


# paddle_check.py: the operator's one-command check that takes the drawing, the
# crop and the app out of the picture. Synthetic text only -- no client data.

def test_paddle_check_reports_what_each_printed_value_read_as():
    import paddle_check
    eng = _Engine(["9.25", "+0.5"], [0.9, 0.8], [[0, 0, 40, 20], [50, 0, 90, 20]])
    rows = paddle_check.check(PaddleBackend(engine=eng))
    assert [r["printed"] for r in rows] == paddle_check.SAMPLES
    assert all(r["read"] == "9.25 +0.5" for r in rows)
    assert all(r["error"] is None for r in rows)


def test_paddle_check_reports_an_error_instead_of_dying():
    import paddle_check
    rows = paddle_check.check(PaddleBackend(engine=_Boom()))
    assert all("RuntimeError" in r["error"] for r in rows)


def test_diameter_sign_look_alikes_are_normalised_to_the_one_the_parser_knows():
    """Measured 2026-12-03 (paddle_check): Paddle reads a printed Ø as U+2205
    (EMPTY SET) or U+2300 (DIAMETER SIGN). parser.py only recognises Ø, so
    '∅12 +0.1 0' parsed as Distance. Normalised here, in the experimental
    backend, so the measured parser is untouched."""
    from app.pipeline.parser import parse_value
    for glyph in ("∅", "⌀", "Ø"):
        eng = _Engine([f"{glyph}12 +0.1 0"], [0.95], [[0, 0, 90, 20]])
        r = PaddleBackend(engine=eng).read_region(_img())
        assert r.text == "Ø12 +0.1 0"
        assert parse_value(r.text).char_type == "Diameter"


# --- per-line boxes for arm A2's two-pass read (2026-12-03) -------------------

def test_detect_lines_returns_each_line_box_text_and_score():
    """Arm A2's two-pass read needs WHERE each line is, not only the joined text."""
    eng = _Engine(["12,5", "+0.1", ""], [0.9, 0.7, 0.5],
                  [[0, 0, 40, 20], [50, 0, 90, 20], [0, 30, 10, 39]])
    lines = PaddleBackend(engine=eng).detect_lines(_img())
    assert lines == [((0, 0, 40, 20), "12,5", 0.9), ((50, 0, 90, 20), "+0.1", 0.7)]


def test_detect_lines_maps_diameter_look_alikes_like_read_region():
    eng = _Engine(["∅5"], [0.9], [[0, 0, 40, 20]])
    assert PaddleBackend(engine=eng).detect_lines(_img())[0][1] == "Ø5"


def test_detect_lines_reraises_a_failing_predict():
    with pytest.raises(RuntimeError):
        PaddleBackend(engine=_Boom()).detect_lines(_img())


def test_detect_lines_returns_int_boxes_for_float_input_boxes():
    eng = _Engine(["7"], [0.9], [[0.4, 0.6, 40.7, 20.2]])
    box = PaddleBackend(engine=eng).detect_lines(_img())[0][0]
    assert box == (0, 0, 40, 20)
    assert all(type(v) is int for v in box)


def test_read_region_orders_by_the_raw_float_boxes_not_truncated_ones():
    """Truncating 19.9 -> 19 would put 'b' on the first line's grouping
    boundary differently; read_region must keep ordering by the raw values."""
    eng = _Engine(["b", "a"], [0.9, 0.9],
                  [[60.0, 9.9, 90.0, 19.9], [0.0, 0.2, 40.0, 10.2]])
    r = PaddleBackend(engine=eng).read_region(_img())
    assert r.text == "a b"
    assert r.confidence == pytest.approx(0.9)
