"""Join rule firings on the exported rows to the positions the client
crossed out (spec §3.4). Synthetic marks and tables only."""
from app.eval import feedback_class as fc
from app.models import Characteristic

TABLE = """# Feedback X

| Pos | Merkmal | Nennmaß | O-TOL | U-TOL | yellow | Excel G | PDF verdict | PDF remark(s) | method |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Distance | 20 | 0,1 | -0,1 |  |  |  |  |  |
| 2 | Distance | 4 |  |  |  |  | discard |  | cross |
| 3 | Distance | 12,5 |  |  |  |  |  | remark | arrow |
| 4 | Distance | 7 |  |  |  |  |  |  |  |
"""
MARKS = {"kind": "feedback-marks", "links": [
    {"id": "l1", "balloon_pos": [2], "method": "cross", "verdict": "discard"},
    {"id": "l2", "balloon_pos": [3], "method": "arrow", "verdict": None},
]}


def _rows():
    def c(pos, raw, nominal):
        return Characteristic(pos=pos, kind="dimension", raw_text=raw,
                              char_type="Distance", nominal=nominal,
                              target_region=(0, 0, 1, 1))
    return [c(1, "20 \u00b10,1", "20"), c(2, "4x", "4"), c(3, "(12,5)", "12,5"),
            c(4, "(7)", "7")]


def _table():
    return fc.table_rows(TABLE)


def test_table_rows_reads_nominal_merkmal_yellow_and_remark_per_pos():
    t = _table()
    assert t[1] == {"nominal": "20", "merkmal": "Distance",
                    "yellow": False, "remarked": False}
    assert t[3]["remarked"] is True       # PDF remark cell
    assert t[4]["remarked"] is False


def test_an_excel_g_remark_counts_as_remarked_and_y_as_yellow():
    md = TABLE.replace("| 4 | Distance | 7 |  |  |  |  |",
                       "| 4 | Distance | 7 |  |  | Y | remark |")
    t = fc.table_rows(md)
    assert t[4]["yellow"] and t[4]["remarked"]


def test_table_rows_splits_on_unescaped_pipes_and_unescapes_cells():
    md = TABLE.replace("| 4 | Distance | 7 |", "| 4 | Distance | a\\|b<br>c |")
    assert fc.table_rows(md)[4]["nominal"] == "a|b\nc"


def test_a_crossed_count_is_a_hit_and_nothing_else():
    r = fc.part_counts(_rows(), MARKS, _table(), ["count_multiplier"])
    assert r["measured"]
    assert r["rules"]["count_multiplier"] == {
        "fired": 1, "hit_crossed": 1, "misfire_remarked": 0,
        "misfire_untouched": 0}


def test_a_firing_on_a_remarked_uncrossed_row_is_a_remarked_misfire():
    r = fc.part_counts(_rows(), MARKS, _table(), ["reference_dim"])
    # Pos 3 carries a remark, pos 4 nothing: only pos 4 counts against a rule.
    assert r["rules"]["reference_dim"] == {
        "fired": 2, "hit_crossed": 0, "misfire_remarked": 1,
        "misfire_untouched": 1}


def test_a_flag_rule_reports_crossed_and_kept_not_hit_and_misfire(monkeypatch):
    monkeypatch.setitem(fc.FLAG_RULES, "t_flag", lambda c: c.pos in (2, 3))
    r = fc.part_counts(_rows(), MARKS, _table(), ["t_flag"])
    assert r["rules"]["t_flag"] == {"fired": 2, "on_crossed": 1, "on_kept": 1}


def test_rows_that_do_not_reproduce_the_export_are_not_measured():
    rows = _rows()
    rows[0].nominal = "21"
    r = fc.part_counts(rows, MARKS, _table(), ["count_multiplier"])
    assert r == {"measured": False, "mismatch": 1}


def test_swapped_positions_with_equal_nominals_are_not_measured():
    rows = _rows()
    rows[0].nominal = rows[1].nominal = "5"
    rows[0].char_type = "Diameter"
    md = TABLE.replace("| 1 | Distance | 20 |", "| 1 | Distance | 5 |")\
              .replace("| 2 | Distance | 4 |", "| 2 | Diameter | 5 |")
    r = fc.part_counts(rows, MARKS, fc.table_rows(md), ["count_multiplier"])
    assert r == {"measured": False, "mismatch": 2}


def test_a_yellow_row_is_exempt_from_the_value_check_but_must_exist():
    rows = _rows()
    rows[0].nominal = "99"                  # the client edited this cell
    md = TABLE.replace("| 1 | Distance | 20 | 0,1 | -0,1 |  |",
                       "| 1 | Distance | 20 | 0,1 | -0,1 | Y |")
    assert fc.part_counts(rows, MARKS, fc.table_rows(md),
                          ["count_multiplier"])["measured"]
    r = fc.part_counts(rows[1:], MARKS, fc.table_rows(md), ["count_multiplier"])
    assert r == {"measured": False, "mismatch": 1}


def test_a_missing_row_is_a_mismatch():
    r = fc.part_counts(_rows()[:3], MARKS, _table(), ["reference_dim"])
    assert r == {"measured": False, "mismatch": 1}


def test_swapped_yellow_rows_are_not_measured():
    """A client edit touches one cell; a swap changes nominal AND type."""
    rows = _rows()
    rows[0].nominal, rows[0].char_type = "5", "Diameter"
    rows[1].nominal, rows[1].char_type = "6", "Radius"
    md = TABLE.replace("| 1 | Distance | 20 | 0,1 | -0,1 |  |",
                       "| 1 | Distance | 20 | 0,1 | -0,1 | Y |")\
              .replace("| 2 | Distance | 4 |  |  |  |", "| 2 | Distance | 4 |  |  | Y |")
    r = fc.part_counts(rows, MARKS, fc.table_rows(md), ["count_multiplier"])
    assert r == {"measured": False, "mismatch": 2}


def test_an_accepted_yellow_edit_is_counted():
    rows = _rows()
    rows[0].nominal = "99"
    md = TABLE.replace("| 1 | Distance | 20 | 0,1 | -0,1 |  |",
                       "| 1 | Distance | 20 | 0,1 | -0,1 | Y |")
    r = fc.part_counts(rows, MARKS, fc.table_rows(md), ["count_multiplier"])
    assert r["measured"] and r["n_yellow_exempt"] == 1


def test_a_method_only_mark_counts_as_remarked():
    """An arrow or leader with no text is still a mark the client made."""
    md = TABLE.replace("| 4 | Distance | 7 |  |  |  |  |  |  |  |",
                       "| 4 | Distance | 7 |  |  |  |  |  |  | arrow |")
    assert fc.table_rows(md)[4]["remarked"] is True
    r = fc.part_counts(_rows(), MARKS, fc.table_rows(md), ["reference_dim"])
    assert r["rules"]["reference_dim"]["misfire_untouched"] == 0
