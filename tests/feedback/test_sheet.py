import openpyxl
from openpyxl.styles import PatternFill

from app.feedback.sheet import read_sheet

from .conftest import make_sheet


def test_rows_by_pos_with_yellow_flag_and_column_g(tmp_path):
    """The client's yellow fill and column-G remark are the whole feedback signal in the workbook; losing either leaves a balloon looking untouched."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [
        (1, "Distance", "10", "0,1", "-0,1", False, None),
        (2, "Radius", "1,6", None, None, True, "Siehe Allgemeintoleranz"),
    ])
    sheet = read_sheet(path)
    rows = sheet.rows
    assert sorted(rows) == [1, 2] and sheet.sheet_name == "Inspection"
    assert (rows[1].nominal, rows[1].upper, rows[1].yellow, rows[1].remark) == ("10", "0,1", False, "")
    assert (rows[2].char_type, rows[2].upper, rows[2].yellow, rows[2].remark) == \
        ("Radius", "", True, "Siehe Allgemeintoleranz")


def test_header_rows_and_blank_lines_are_skipped(tmp_path):
    """Our export has two header rows and clients leave stray lines; reading those as balloon positions would invent rows or crash."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None)])
    wb = openpyxl.load_workbook(path)
    wb.active.append([])
    wb.active.append([None, "stray"])
    wb.save(path)
    sheet = read_sheet(path)
    assert sorted(sheet.rows) == [1]
    assert [r.row for r in sheet.rows_without_pos] == [5]   # the stray line has content, so it is reported


def test_any_solid_fill_counts_as_client_marked(tmp_path):
    """Our export applies no fills at all, so whatever colour the client used
    (orange, not only yellow) is their mark; the field keeps the name `yellow`."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None)])
    wb = openpyxl.load_workbook(path)
    wb.active["B3"].fill = PatternFill(fill_type="solid", fgColor="FFFFC000")
    wb.save(path)
    assert read_sheet(path).rows[1].yellow is True


def test_pos_cells_are_parsed_strictly(tmp_path):
    """A Pos typed as text, a float, or a bool-looking cell must neither be lost
    nor invent a balloon: 3.0 and '4' are positions, 2.5, 'x' and True are not."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [
        (3.0, "A", "1", None, None, False, None),
        (" 4.0 ", "B", "1", None, None, False, None),
        (2.5, "C", "1", None, None, False, None),
        ("x", "D", "1", None, None, False, None),
        (True, "E", "1", None, None, False, None),
        ("7", "F", "1", None, None, False, None),
    ])
    sheet = read_sheet(path)
    assert sorted(sheet.rows) == [3, 4, 7]
    assert len(sheet.rows_without_pos) == 3


def test_a_duplicate_pos_keeps_the_first_row_and_is_recorded(tmp_path):
    """A later row must not silently overwrite the first: which one the
    balloon belongs to is exactly what the operator has to be told."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [
        (1, "Distance", "10", None, None, False, "first"),
        (1, "Radius", "99", None, None, False, "second"),
    ])
    sheet = read_sheet(path)
    assert sheet.rows[1].remark == "first" and sheet.duplicate_pos == [1]


def test_a_row_added_without_a_pos_is_kept_with_its_cells(tmp_path):
    """A characteristic the client ADDED has no balloon number; it is the
    missed-region feedback this tool exists for and must be listed, not dropped."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None)])
    wb = openpyxl.load_workbook(path)
    wb.active.append([None, "Radius", "R3", "0,1", "-0,1", None, "fehlt auf der Zeichnung"])
    wb.save(path)
    (added,) = read_sheet(path).rows_without_pos
    assert (added.row, added.char_type, added.nominal, added.remark) == (4, "Radius", "R3", "fehlt auf der Zeichnung")


def test_formula_cells_are_read_as_their_cached_value(tmp_path):
    """The client's own Excel stores formula results; without data_only the
    reader would see the formula text instead of the number they typed."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None)])
    wb = openpyxl.load_workbook(path)
    wb.active["A3"] = "=1+0"          # openpyxl writes no cached value
    wb.save(path)
    assert read_sheet(path).rows == {}   # uncached formula reads as empty, never as '=1+0'


def test_a_solid_white_fill_is_not_a_client_mark(tmp_path):
    """Excel users 'clear' a fill by painting it white; reading that as feedback
    would flag rows the client never touched."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [(1, "Distance", "5", None, None, False, None),
                                                     (2, "Distance", "5", None, None, False, None)])
    wb = openpyxl.load_workbook(path)
    wb.active["B3"].fill = PatternFill(fill_type="solid", fgColor="FFFFFFFF")
    wb.active["B4"].fill = PatternFill(fill_type="solid", fgColor="00FFFFFF")
    wb.save(path)
    rows = read_sheet(path).rows
    assert rows[1].yellow is False and rows[2].yellow is False


def test_every_dropped_duplicate_row_is_kept_with_its_cells(tmp_path):
    """Keeping the first row must not lose the client's remark on a later one."""
    path = make_sheet(tmp_path / "p_feedback.xlsx", [
        (1, "Distance", "10", None, None, False, "first"),
        (1, "Radius", "99", "0,1", "-0,1", False, "second"),
        (1, "Angle", "5", None, None, False, "third"),
    ])
    dups = read_sheet(path).duplicate_rows
    assert [(d.row, d.pos, d.remark) for d in dups] == [(4, 1, "second"), (5, 1, "third")]
    assert (dups[0].char_type, dups[0].nominal, dups[0].upper) == ("Radius", "99", "0,1")
