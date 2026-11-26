from app.feedback.sheet import read_sheet

from .conftest import make_sheet


def test_rows_by_pos_with_yellow_flag_and_column_g(tmp_path):
    """The client's yellow fill and column-G remark are the whole feedback signal in the workbook; losing either leaves a balloon looking untouched."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [
        (1, "Distance", "10", "0,1", "-0,1", False, None),
        (2, "Radius", "1,6", None, None, True, "Siehe Allgemeintoleranz"),
    ])
    rows = read_sheet(path)
    assert sorted(rows) == [1, 2]
    assert (rows[1].nominal, rows[1].upper, rows[1].yellow, rows[1].remark) == ("10", "0,1", False, "")
    assert (rows[2].char_type, rows[2].upper, rows[2].yellow, rows[2].remark) == \
        ("Radius", "", True, "Siehe Allgemeintoleranz")


def test_header_rows_and_blank_lines_are_skipped(tmp_path):
    """Our export has two header rows and clients leave stray lines; reading those as balloon positions would invent rows or crash."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None)])
    import openpyxl
    wb = openpyxl.load_workbook(path)
    wb.active.append([])
    wb.active.append([None, "stray"])
    wb.save(path)
    assert sorted(read_sheet(path)) == [1]
