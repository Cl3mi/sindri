"""score --second-read-check, the pure half: what a second reader's text
would do to the three registered uses, gold pairs held fixed
(docs/plans/2026-12-03-paddle-second-read-registration.md)."""
import json

from app.eval.models import (GoldCharacteristic, GoldDoc, MatchParams,
                             PredictionDump, ReviewCostWeights, RunConfig)
from app.eval.score import score_doc
from app.eval.second_read import SecondRead, second_read_report
from app.models import Characteristic, ExtractionResult

SCALE = 300 / 72.0
RECT = (0.0, 0.0, 1191.0, 842.0)


def _pt_box(x, y):
    return (SCALE * (x - 15), SCALE * (y - 5), SCALE * (x + 15), SCALE * (y + 5))


def _row(pos, x, y, raw, nominal, flagged, **kw):
    return Characteristic(pos=pos, target_region=_pt_box(x, y), raw_text=raw,
                          nominal=nominal, char_type=kw.pop("char_type", "Distance"),
                          needs_review=flagged, kind="dimension", **kw)


def _case(rows, golds, reads):
    gold = GoldDoc(doc_id="D", pdf="d.pdf", excel="d.xlsx", page_rect=RECT,
                   characteristics=[GoldCharacteristic(balloon=i + 1, position_pt=xy,
                                                       char_type="Distance", nominal=n)
                                    for i, (xy, n) in enumerate(golds)])
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=rows))
    score = score_doc(dump, gold, ReviewCostWeights(), MatchParams())
    return score, second_read_report({"D": dump}, {"D": gold}, [score],
                                     {"D": reads}, {"D": "ok"})


def test_use1_counts_a_fix_on_a_flagged_misread():
    """Flagged row the VLM misread (12 for 21); Paddle reads 21: a fix."""
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21")})
    assert r["use1:fix"] == 1 and r["use1:break"] == 0


def test_use1_counts_a_break_and_ignores_unflagged_rows():
    rows = [_row(1, 100, 100, "21", "21", True), _row(2, 300, 300, "33", "33", False)]
    score, r = _case(rows, [((100, 100), "21"), ((300, 300), "33")],
                     {1: SecondRead(text="12"), 2: SecondRead(text="99")})
    assert r["use1:fix"] == 0 and r["use1:break"] == 1


def test_use1_skips_an_empty_or_identical_second_read():
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(text="")})
    assert r["use1:fix"] == r["use1:break"] == 0
    assert r["pairs:paddle_empty"] == 1


def test_use3_flags_disagreeing_unflagged_rows_and_reprices_the_guards():
    """Unflagged: one correct row Paddle agrees with, one correct row it
    contradicts (cost), one escaped error it contradicts (caught), and one
    unflagged phantom it reads as empty (leaves the delivered set)."""
    rows = [_row(1, 100, 100, "21", "21", False), _row(2, 300, 300, "33", "33", False),
            _row(3, 500, 500, "12", "12", False), _row(4, 900, 700, "7", "7", False)]
    golds = [((100, 100), "21"), ((300, 300), "33"), ((500, 500), "45")]
    reads = {1: SecondRead(text="21"), 2: SecondRead(text="38"),
             3: SecondRead(text="45"), 4: SecondRead(text="")}
    score, r = _case(rows, golds, reads)
    assert r["use3:caught_escaped"] == 1
    assert r["use3:cost_correct"] == 1
    assert r["use3:phantoms_flagged"] == 1
    base, after = r["use3:base"], r["use3:after"]
    assert base == {"correct": 2, "escaped": 1, "false_unflagged": 1, "n_gold": 3}
    assert after == {"correct": 1, "escaped": 0, "false_unflagged": 0, "n_gold": 3}


def test_use2_reports_one_click_fixes_and_noise():
    rows = [_row(1, 100, 100, "12", "12", True), _row(2, 300, 300, "33", "33", True)]
    score, r = _case(rows, [((100, 100), "21"), ((300, 300), "33")],
                     {1: SecondRead(text="21"), 2: SecondRead(text="38")})
    assert r["use2:flagged_wrong_paddle_right"] == 1
    assert r["use2:flagged_right_paddle_disagrees"] == 1


def test_gate_parse_identity_errors_and_unread_rows():
    score, r = _case([_row(1, 100, 100, "21", "21", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21", error=True, seconds=0.5)})
    assert r["gate:n_pairs"] == 1 and r["gate:identical"] == 1
    assert r["gate:paddle_error"] == 1 and r["gate:not_read"] == 0
    assert r["gate:scale_mismatch"] == 0


def test_kind_breakdown_and_timing():
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21", seconds=0.25)})
    assert r["kind:dimension:use1:fix"] == 1
    assert r["timing"]["n_reads"] == 1 and r["timing"]["median_s"] == 0.25


def test_report_is_values_blind():
    """Counts only: no read or gold value may appear in the digest, and no key
    may be a bare field name the pre-commit hook treats as a stored value."""
    score, r = _case([_row(1, 100, 100, "12.345", "12.345", True)], [((100, 100), "98.765")],
                     {1: SecondRead(text="56.789")})
    blob = json.dumps(r)
    for v in ("12.345", "98.765", "56.789"):
        assert v not in blob
    assert '"upper_tol"' not in blob and '"lower_tol"' not in blob
