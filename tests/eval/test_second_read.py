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
    assert r["use2:flagged_right_paddle_differs"] == 1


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


# --- review amendments (2026-12-03, before any number) ----------------------

def _build(doc_id, rows, golds, suggestions=()):
    gold = GoldDoc(doc_id=doc_id, pdf="d.pdf", excel="d.xlsx", page_rect=RECT,
                   characteristics=[GoldCharacteristic(balloon=i + 1, position_pt=xy,
                                                       char_type="Distance", nominal=n)
                                    for i, (xy, n) in enumerate(golds)])
    dump = PredictionDump(doc_id=doc_id, config=RunConfig(model_id="stub", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=rows,
                                                  suggestions=list(suggestions)))
    return dump, gold, score_doc(dump, gold, ReviewCostWeights(), MatchParams())


def _multi(docs, reads, statuses):
    """docs: {doc_id: (rows, golds[, suggestions])}."""
    built = {d: _build(d, *args) for d, args in docs.items()}
    return second_read_report({d: b[0] for d, b in built.items()},
                              {d: b[1] for d, b in built.items()},
                              [b[2] for b in built.values()], reads, statuses)


_USE3_ROWS = [_row(1, 100, 100, "21", "21", False), _row(2, 300, 300, "33", "33", False),
              _row(3, 500, 500, "12", "12", False), _row(4, 900, 700, "7", "7", False)]
_USE3_GOLDS = [((100, 100), "21"), ((300, 300), "33"), ((500, 500), "45")]
_USE3_READS = {1: SecondRead(text="21"), 2: SecondRead(text="38"),
               3: SecondRead(text="45"), 4: SecondRead(text="")}


def test_use3_guards_exact_values():
    _, r = _case(_USE3_ROWS, _USE3_GOLDS, _USE3_READS)
    g = r["use3:guards"]
    assert g["base"] == {"precision": 0.6667, "delivered_precision": 0.5, "rate": 0.6667}
    assert g["after"] == {"precision": 1.0, "delivered_precision": 1.0, "rate": 0.3333}


def test_identical_second_read_is_neither_fix_nor_break():
    rows = [_row(1, 100, 100, "12", "12", True), _row(2, 300, 300, "33", "33", True)]
    _, r = _case(rows, [((100, 100), "21"), ((300, 300), "33")],
                 {1: SecondRead(text="12"), 2: SecondRead(text="33")})
    assert r["use1:fix"] == 0 and r["use1:break"] == 0


def test_wrong_vlm_and_a_different_wrong_second_read_is_neither():
    _, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                 {1: SecondRead(text="13")})
    assert r["use1:fix"] == 0 and r["use1:break"] == 0


def test_empty_second_read_on_an_unflagged_correct_row_is_a_use3_cost():
    _, r = _case([_row(1, 100, 100, "21", "21", False)], [((100, 100), "21")],
                 {1: SecondRead(text="")})
    assert r["use3:cost_correct"] == 1


def test_skipped_docs_are_excluded_from_base_and_counted():
    ok = ([_row(1, 100, 100, "21", "21", False)], [((100, 100), "21")])
    docs = {"A": ok, "B": ok, "C": ok}
    r = _multi(docs, {"A": {1: SecondRead(text="21")}},
               {"A": "ok", "B": "scale_mismatch", "C": "no_drawing"})
    assert r["gate:scale_mismatch"] == 1 and r["gate:no_drawing"] == 1
    assert r["use3:base"]["n_gold"] == 1 and r["use3:base"]["correct"] == 1
    assert r["use3:docs_scored"] == 3 and r["use3:docs_counted"] == 1
    assert r["use3:base_reconciles"] is True


def test_base_reconciles_on_the_normal_case():
    _, r = _case(_USE3_ROWS, _USE3_GOLDS, _USE3_READS)
    assert r["use3:base_reconciles"] is True
    assert r["use3:docs_scored"] == r["use3:docs_counted"] == 1


def test_unread_unflagged_phantom_is_counted_not_silently_skipped():
    _, r = _case([_row(1, 900, 700, "7", "7", False)], [], {})
    assert r["gate:not_read"] == 1
    assert r["use3:base"]["false_unflagged"] == 1


def test_use2_split_empty_vs_differs_and_kind_breakdown():
    rows = [_row(1, 100, 100, "12", "12", True), _row(2, 300, 300, "33", "33", True),
            _row(3, 500, 500, "44", "44", True)]
    golds = [((100, 100), "21"), ((300, 300), "33"), ((500, 500), "44")]
    _, r = _case(rows, golds, {1: SecondRead(text="21"), 2: SecondRead(text="38"),
                               3: SecondRead(text="")})
    assert r["use2:flagged_right_paddle_differs"] == 1
    assert r["use2:flagged_right_paddle_empty"] == 1
    assert "use2:flagged_right_paddle_disagrees" not in r
    assert r["kind:dimension:use2:flagged_wrong_paddle_right"] == 1
    assert r["kind:dimension:use2:flagged_right_paddle_differs"] == 1
    assert r["kind:dimension:use2:flagged_right_paddle_empty"] == 1


def test_use3_kind_breakdown():
    _, r = _case(_USE3_ROWS, _USE3_GOLDS, _USE3_READS)
    assert r["kind:dimension:use3:caught_escaped"] == 1
    assert r["kind:dimension:use3:cost_correct"] == 1
    assert r["kind:dimension:use3:phantoms_flagged"] == 1


def test_false_detection_bucket_and_phantom_parse_identity():
    rows = [_row(1, 900, 700, "7", "7", False), _row(2, 900, 100, "8", "8", False),
            _row(3, 100, 700, "9", "9", True), _row(4, 500, 100, "6", "6", True)]
    reads = {1: SecondRead(text="7"), 2: SecondRead(text=""),
             3: SecondRead(text="5"), 4: SecondRead(text="6")}
    _, r = _case(rows, [], reads)
    assert r["false_detection:unflagged:agree"] == 1
    assert r["false_detection:unflagged:empty"] == 1
    assert r["false_detection:flagged:differs"] == 1
    assert r["false_detection:flagged:agree"] == 1
    assert r["gate:n_phantoms"] == 4 and r["gate:phantom_identical"] == 4


def test_tray_rows_are_counted_only_for_counted_docs():
    tray = [_row(9, 700, 400, "5", "5", True)]
    ok = ([_row(1, 100, 100, "21", "21", False)], [((100, 100), "21")], tray)
    docs = {"A": ok, "B": ok}
    r = _multi(docs, {"A": {1: SecondRead(text="21")}},
               {"A": "ok", "B": "no_drawing"})
    assert r["tray:rows"] == 1


def test_a_degenerate_row_is_counted_apart_and_never_judged():
    score, r = _case([_row(1, 100, 100, "12", "12", True)], [((100, 100), "21")],
                     {1: SecondRead(degenerate=True)})
    assert r["gate:degenerate"] == 1
    assert r["pairs:paddle_empty"] == 0 and r["use1:fix"] == r["use2:flagged_wrong_paddle_right"] == 0
    assert r["gate:not_read"] == 0


def test_duplicate_positions_are_summed_into_the_gate():
    score, r = _case([_row(1, 100, 100, "21", "21", True)], [((100, 100), "21")],
                     {1: SecondRead(text="21", duplicates=2)})
    assert r["gate:duplicate_pos"] == 2


def test_a_junk_read_is_neither_use1_fix_nor_break_but_is_a_use2_disagreement():
    """Use 1 (registration): a flagged row takes the second value only when its
    PARSED value differs AND is non-empty. "A" parses to no nominal, so on a
    flagged VLM-right row it is no break -- the product rule would never apply
    it. Use 2 keeps the raw semantics: an unparseable read still disagrees with
    a flagged row, which is the signal a reviewer would want."""
    _, r = _case([_row(1, 100, 100, "21", "21", True)], [((100, 100), "21")],
                 {1: SecondRead(text="A")})
    assert r["use1:fix"] == 0 and r["use1:break"] == 0
    assert "kind:dimension:use1:break" not in r
    assert r["use2:flagged_right_paddle_differs"] == 1


def test_a_duplicate_pos_resolves_last_wins_like_the_scorer():
    """score.py's pred_by_pos keeps the LAST row of a shared pos, so
    pair.fields_correct describes that row; read_rows reads it and the report
    must pair its text with it, or the second read is judged against a row the
    pair never described."""
    first = _row(1, 100, 100, "21", "21", False)
    second = _row(1, 900, 900, "99", "99", False)
    # The score is built from a ONE-row dump on purpose: score_doc's pairs name
    # rows by pos, and with two rows sharing a pos it is unspecified which one
    # the matcher paired. The report then gets the TWO-row dump, which is the
    # shape read_rows saw, so only the report's pos index can pick the row.
    score, _ = _case([first], [((100, 100), "21")], {})
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=[first, second]))
    gold = GoldDoc(doc_id="D", pdf="d.pdf", excel="d.xlsx", page_rect=RECT,
                   characteristics=[GoldCharacteristic(balloon=1, position_pt=(100, 100),
                                                       char_type="Distance", nominal="21")])
    r = second_read_report({"D": dump}, {"D": gold}, [score],
                           {"D": {1: SecondRead(text="99")}}, {"D": "ok"})
    # The read "99" belongs to the LAST row (99). Under first-wins it would be
    # compared with "21": a phantom disagreement that prices a correct unflagged
    # row as a use-3 cost.
    assert r["gate:n_pairs"] == 1 and r["use3:cost_correct"] == 0


def test_a_page_mismatch_doc_is_skipped_and_counted():
    rows = [_row(1, 100, 100, "21", "21", True)]
    score, _ = _case(rows, [((100, 100), "21")], {})
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=rows))
    r = second_read_report({"D": dump}, {"D": GoldDoc(doc_id="D", pdf="d.pdf", excel="d.xlsx",
                           page_rect=RECT, characteristics=[])}, [score], {},
                           {"D": "page_mismatch"})
    assert r["gate:page_mismatch"] == 1 and r["use3:docs_counted"] == 0


def test_a_stale_score_without_false_unflagged_fails_loudly():
    import pytest
    score, _ = _case([_row(1, 100, 100, "21", "21", True)], [((100, 100), "21")], {})
    score.false_unflagged = None
    with pytest.raises(ValueError, match="stale score without false_unflagged"):
        _case_report(score)


def _case_report(score):
    return second_read_report({"D": None}, {"D": None}, [score], {}, {"D": "ok"})


def test_the_rasteriser_is_recorded_in_the_digest():
    from app.eval.second_read import rasteriser_version
    assert rasteriser_version().startswith("PyMuPDF ")
    r = second_read_report({}, {}, [], {}, {}, rasteriser="PyMuPDF x")
    assert r["rasteriser"] == "PyMuPDF x"


# --- arm A2: scan parse mode, per-field breakdown, orientation split --------

def _gold(balloon, xy, char_type, nominal, upper="", lower=""):
    return GoldCharacteristic(balloon=balloon, position_pt=xy, char_type=char_type,
                              nominal=nominal, upper_tol=upper, lower_tol=lower)


def _case_full(rows, golds, reads, **kw):
    """Like _case, but with fully specified gold rows and report kwargs."""
    gold = GoldDoc(doc_id="D", pdf="d.pdf", excel="d.xlsx", page_rect=RECT,
                   characteristics=golds)
    dump = PredictionDump(doc_id="D", config=RunConfig(model_id="stub", dpi=300),
                          scale=SCALE, page_rect=RECT,
                          result=ExtractionResult(characteristics=rows))
    score = score_doc(dump, gold, ReviewCostWeights(), MatchParams())
    return second_read_report({"D": dump}, {"D": gold}, [score], {"D": reads},
                              {"D": "ok"}, **kw)


def test_scan_parse_splits_the_count_off_before_parsing():
    """"4x Ø5" parses as nominal 4 under the pipeline's parser, so it is no fix;
    the scan tool splits the count first, and the same read then fixes the row."""
    rows = [_row(1, 100, 100, "4", "4", True)]
    golds = [_gold(1, (100, 100), "Diameter", "5")]
    reads = {1: SecondRead(text="4x Ø5")}
    assert _case_full(rows, golds, reads)["use1:fix"] == 0
    scan = _case_full(rows, golds, reads, parse_mode="scan")
    assert scan["use1:fix"] == 1 and scan["use1:break"] == 0


def test_scan_parse_takes_the_gdt_path_from_a_symbol_when_the_kind_gives_no_hint():
    """The row's kind is "dimension" (no hint). A recognised GD&T symbol in the
    read picks the gdt path under scan parsing, as the scan tool does."""
    from app.pipeline.parser import parse_value
    expect = parse_value("⊥ 0.05", hint="gdt")
    rows = [_row(1, 100, 100, "0.05", "0.05", True)]
    golds = [_gold(1, (100, 100), expect.char_type, expect.nominal,
                   expect.upper_tol or "", expect.lower_tol or "")]
    reads = {1: SecondRead(text="⊥ 0.05")}
    assert expect.char_type == "Perpendicularity"
    assert _case_full(rows, golds, reads)["use1:fix"] == 0
    assert _case_full(rows, golds, reads, parse_mode="scan")["use1:fix"] == 1


def test_per_field_breakdown_counts_vlm_and_paddle_per_field():
    rows = [
        # A: VLM wrong nominal / right upper tol; Paddle right nominal, no tol.
        _row(1, 100, 100, "12", "12", True, upper_tol="+0.1"),
        # B: Paddle reads nothing.
        _row(2, 300, 300, "33", "33", True),
        # C: gold carries no char_type.
        _row(3, 500, 500, "44", "44", True),
    ]
    golds = [_gold(1, (100, 100), "Distance", "21", upper="+0.1"),
             _gold(2, (300, 300), "Distance", "33"),
             _gold(3, (500, 500), "", "44")]
    r = _case_full(rows, golds, {1: SecondRead(text="21"), 2: SecondRead(text=""),
                                 3: SecondRead(text="44")})
    g = lambda k: r.get(k, 0)
    assert g("field:nominal:vlm_right") == 2          # B, C
    assert g("field:nominal:paddle_right") == 2       # A, C
    assert g("field:upper_tol:vlm_right") == 3        # A matches, B and C both empty
    assert g("field:upper_tol:paddle_right") == 1     # only C: A lost the tolerance, B read nothing
    assert g("field:lower_tol:paddle_right") == 2
    assert g("field:char_type:vlm_right") == 2        # C has no gold char_type
    assert g("field:char_type:paddle_right") == 1
    assert g("field:char_type:gold_none") == 1
    assert all(g(f"field:{f}:paddle_empty") == 1
               for f in ("nominal", "upper_tol", "lower_tol", "char_type"))


def test_variant_and_parse_mode_are_recorded_with_pipeline_defaults():
    _, r = _case([_row(1, 100, 100, "21", "21", True)], [((100, 100), "21")],
                 {1: SecondRead(text="21")})
    assert r["variant"] == "pipeline" and r["parse_mode"] == "pipeline"
    r = second_read_report({}, {}, [], {}, {}, parse_mode="scan", variant="twopass")
    assert r["variant"] == "twopass" and r["parse_mode"] == "scan"


def test_orientation_split_mirrors_the_use_counters():
    """Vertical boxes are reported apart (registration: diagnostic, no keep rule)."""
    rows = [_row(1, 100, 100, "12", "12", True),     # flagged, wrong -> fix (vertical)
            _row(2, 300, 300, "33", "33", True),     # flagged, right -> break (horizontal)
            _row(3, 500, 500, "12", "12", False),    # escaped, contradicted (vertical)
            _row(4, 700, 100, "55", "55", False)]    # correct, contradicted (horizontal)
    golds = [_gold(1, (100, 100), "Distance", "21"), _gold(2, (300, 300), "Distance", "33"),
             _gold(3, (500, 500), "Distance", "45"), _gold(4, (700, 100), "Distance", "55")]
    reads = {1: SecondRead(text="21", vertical=True), 2: SecondRead(text="38"),
             3: SecondRead(text="45", vertical=True), 4: SecondRead(text="56")}
    r = _case_full(rows, golds, reads)
    g = lambda k: r.get(k, 0)
    assert g("orient:vertical:use1:fix") == 1 and g("orient:horizontal:use1:fix") == 0
    assert g("orient:horizontal:use1:break") == 1 and g("orient:vertical:use1:break") == 0
    assert g("orient:vertical:use3:caught_escaped") == 1
    assert g("orient:horizontal:use3:cost_correct") == 1
    assert g("orient:vertical:pairs") == 2 and g("orient:horizontal:pairs") == 2
    assert g("orient:vertical:vlm_right") == 0 and g("orient:horizontal:vlm_right") == 2
    assert g("orient:vertical:paddle_right") == 2 and g("orient:horizontal:paddle_right") == 0
    # The unsplit totals are unchanged by the split.
    assert g("use1:fix") == 1 and g("use1:break") == 1


def test_flagged_phantoms_are_split_by_orientation_too():
    """Unflagged phantoms the second read contradicts are use3's third counter;
    the orientation split must sum to the unsplit total like the other two."""
    rows = [_row(1, 100, 100, "7", "7", False), _row(2, 300, 300, "8", "8", False)]
    reads = {1: SecondRead(text="", vertical=True), 2: SecondRead(text="9")}
    r = _case_full(rows, [], reads)
    g = lambda k: r.get(k, 0)
    assert g("use3:phantoms_flagged") == 2
    assert g("orient:vertical:use3:phantoms_flagged") == 1
    assert g("orient:horizontal:use3:phantoms_flagged") == 1
