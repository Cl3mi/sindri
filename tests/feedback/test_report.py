import json

from app.feedback import crosses, extract, link
from app.feedback.extract import extract_page
from app.feedback.link import link_page
from app.feedback.report import build_checks, marks_json, table_md, thresholds
from app.feedback.sheet import Sheet, SheetRow, UnnumberedRow


def row(pos, remark="", yellow=False):
    return SheetRow(pos, "Distance", "10", "0,1", "-0,1", yellow, remark)


def page_with_markup(page_builder):
    return (page_builder
            .balloon(1, (100, 100), (150, 90, 200, 110))
            .balloon(2, (100, 300), (150, 290, 200, 310))
            .text((400, 400), "GEHEIM 42,5", color=(0, 0, 0))       # drawing text
            .text((250, 200), "Nennmass ist 5")                      # remark
            .arrow((250, 202), (108, 298))                           # remark -> balloon 2
            .line((90, 90), (110, 110)).line((110, 90), (90, 110))   # cross over balloon 1
            .build())


def test_checks_pass_on_a_consistent_page(page_builder):
    """A clean page must report no problems, or the operator learns to ignore the checks that are meant to catch missed primitives."""
    pm = extract_page(page_with_markup(page_builder), original_red=[])
    lr = link_page(pm)
    chk = build_checks(pm, lr, Sheet(rows={1: row(1), 2: row(2)}))
    assert chk["problems"] == [] and chk["n_balloons"] == 2


def test_checks_name_missing_and_extra_positions(page_builder):
    """A sheet row with no balloon (or the reverse) means the page and workbook disagree; naming the positions is what lets the operator find the cause."""
    pm = extract_page(page_with_markup(page_builder), original_red=[])
    chk = build_checks(pm, link_page(pm), Sheet(rows={2: row(2), 3: row(3)}))
    assert chk["missing_pos"] == [3] and chk["extra_pos"] == [1] and len(chk["problems"]) == 2


def test_table_joins_excel_remark_pdf_verdict_and_pdf_remark(page_builder):
    """The per-balloon row is the debugging product: the Excel remark, the page verdict and the page remark must land on the same line."""
    pm = extract_page(page_with_markup(page_builder), original_red=[])
    lr = link_page(pm)
    rows = Sheet(rows={1: row(1, "Falsch erkannt", yellow=True), 2: row(2)})
    md = table_md("P1", pm, lr, rows, build_checks(pm, lr, rows))
    line1 = next(l for l in md.splitlines() if l.startswith("| 1 |"))
    line2 = next(l for l in md.splitlines() if l.startswith("| 2 |"))
    assert "Falsch erkannt" in line1 and "discard" in line1 and "| Y |" in line1
    assert "Nennmass ist 5" in line2 and "arrow" in line2


def test_drawing_text_never_reaches_the_output(page_builder):
    """The output may enter agent context only because it holds red remarks and our blue numbers; any other drawing text would break the NDA exception."""
    pm = extract_page(page_with_markup(page_builder), original_red=[])
    lr = link_page(pm)
    rows = Sheet(rows={1: row(1), 2: row(2)})
    chk = build_checks(pm, lr, rows)
    blob = json.dumps(marks_json("P1", pm, lr, chk)) + table_md("P1", pm, lr, rows, chk)
    assert "GEHEIM" not in blob and "42,5" not in blob


def test_pipes_and_newlines_cannot_break_the_table(page_builder):
    """Client remarks are free text; an unescaped pipe or newline would shift columns and misattribute a remark to the wrong balloon."""
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build())
    lr = link_page(pm)
    rows = Sheet(rows={1: row(1, "a | b\nc")})
    md = table_md("P1", pm, lr, rows, build_checks(pm, lr, rows))
    assert "a \\| b<br>c" in md


def _constants(mod):
    """UPPER_CASE numeric scalars and numeric tuples of a module."""
    def numeric(v):
        return (isinstance(v, (int, float)) and not isinstance(v, bool)) or (
            isinstance(v, tuple) and v and all(isinstance(x, (int, float)) for x in v))
    return {k: v for k, v in vars(mod).items() if k.isupper() and numeric(v)}


def test_every_numeric_module_constant_is_recorded_in_thresholds():
    """The marks file records the knobs a run used, so a tuning pass can be read
    back against them. A constant added to extract/crosses/link but not to its
    THRESHOLDS dict would silently go unrecorded; this fails instead."""
    recorded = thresholds()
    for mod in (extract, crosses, link):
        for name, value in _constants(mod).items():
            assert name in recorded, f"{mod.__name__}.{name} missing from thresholds()"
            got = recorded[name]
            assert (tuple(got) if isinstance(got, list) else got) == value


def test_an_arrow_between_two_balloons_is_listed_once_with_its_tied_balloons(page_builder):
    """An ambiguous head has no balloon_pos, so it must not also appear in
    region_no_balloon; the operator needs the tied balloons to resolve it."""
    pm = extract_page(page_builder
                      .balloon(1, (100, 100), (150, 90, 200, 110))
                      .balloon(2, (130, 100), (150, 120, 200, 140))
                      .text((200, 60), "Welches?")
                      .arrow((200, 62), (115, 100)).build())
    lr = link_page(pm)
    assert any(l.ambiguous and l.balloon_candidates for l in lr.links)
    rows = Sheet(rows={1: row(1), 2: row(2)})
    md = table_md("P1", pm, lr, rows, build_checks(pm, lr, rows))
    assert "## region_no_balloon (0)" in md
    assert "balloons tied: [1, 2]" in md


def test_a_blue_number_without_our_circle_is_a_problem(page_builder):
    """Every blue number on our export is a balloon; one with no circle in the scaled range was
    not recognised, so a client mark on it would be lost without a trace."""
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110))
                      .blue_circle((300, 300), 25, "7").build())
    chk = build_checks(pm, link_page(pm), Sheet(rows={1: row(1)}))
    assert chk["unmatched_blue_digits"] == 1
    assert any("blue" in p for p in chk["problems"])


def test_a_cross_over_several_balloons_is_listed_but_not_a_problem(page_builder):
    """One X over two balloons discards both. That may be right, so it is no
    problem, but it is what an operator should eyeball, so it has a section."""
    pm = extract_page(page_builder
                      .balloon(1, (100, 100), (150, 90, 200, 110))
                      .balloon(2, (120, 100), (150, 120, 200, 140))
                      .line((90, 90), (130, 110)).line((130, 90), (90, 110)).build(),
                      original_red=[])
    lr = link_page(pm)
    rows = Sheet(rows={1: row(1), 2: row(2)})
    chk = build_checks(pm, lr, rows)
    assert chk["multi_balloon_crosses"] == ["l1"] and chk["problems"] == []
    assert "## crosses over several balloons (1)" in table_md("P1", pm, lr, rows, chk)


def test_a_duplicate_sheet_pos_is_a_problem(page_builder):
    """Two rows claiming one balloon number make every remark on it ambiguous; the operator must fix the workbook before trusting the table."""
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build())
    chk = build_checks(pm, link_page(pm), Sheet(rows={1: row(1)}, duplicate_pos=[1]))
    assert any("more than once" in p and "sheet" in p for p in chk["problems"])


def test_rows_added_without_a_pos_get_a_section_and_are_no_problem(page_builder):
    """A characteristic the client added is the missed-region feedback itself:
    it must be shown with its values and remark, and must not fail the checks."""
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build(), original_red=[])
    sheet = Sheet(rows={1: row(1)}, sheet_name="Inspection",
                  rows_without_pos=[UnnumberedRow(4, "Radius", "R3", "0,1", "-0,1", "fehlt")])
    lr = link_page(pm)
    chk = build_checks(pm, lr, sheet)
    assert chk["problems"] == [] and chk["rows_without_pos"] == [4] and chk["sheet"] == "Inspection"
    md = table_md("P1", pm, lr, sheet, chk)
    assert "## rows the client added without a Pos (1)" in md
    assert "row 4" in md and "R3" in md and "fehlt" in md


def test_a_remark_on_a_balloon_with_no_sheet_row_still_appears(page_builder):
    """A balloon missing from the workbook is already a problem, but the client's
    remark on it is the feedback; dropping its table row would hide it."""
    pm = extract_page(page_with_markup(page_builder), original_red=[])
    lr = link_page(pm)
    sheet = Sheet(rows={1: row(1)})
    md = table_md("P1", pm, lr, sheet, build_checks(pm, lr, sheet))
    line2 = next(l for l in md.splitlines() if l.startswith("| 2 |"))
    assert "Nennmass ist 5" in line2


def test_an_arrow_with_no_remark_orients_the_operator_at_its_balloon(page_builder):
    """An unresolved arrow used to be placed at (0, 0), so 'near balloons' listed
    whatever sat in the page corner; it must name the balloon it points at."""
    pm = extract_page(page_builder
                      .balloon(1, (100, 100), (150, 90, 200, 110))
                      .balloon(2, (600, 500), (650, 490, 700, 510))
                      .arrow((560, 400), (606, 492)).build())
    lr = link_page(pm)
    sheet = Sheet(rows={1: row(1), 2: row(2)})
    md = table_md("P1", pm, lr, sheet, build_checks(pm, lr, sheet))
    line = next(l for l in md.splitlines() if l.startswith("- l1 [arrow]"))
    assert line.endswith("near balloons [2, 1]")
    assert next(l for l in lr.links if l.id == "l1").region is not None


def test_carriage_returns_cannot_break_the_table(page_builder):
    """Excel remarks arrive with Windows line endings; a bare CR splits a markdown row just like LF."""
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build())
    lr = link_page(pm)
    sheet = Sheet(rows={1: row(1, "a\r\nb\rc")})
    md = table_md("P1", pm, lr, sheet, build_checks(pm, lr, sheet))
    assert "a<br>b<br>c" in md and "\r" not in md


def test_a_multi_page_feedback_file_is_a_problem(page_builder):
    """Only page 1 is read; silently ignoring further pages would hide client markup, so the checks say so."""
    import fitz
    d = fitz.open()
    d.new_page(width=800, height=600)
    d.new_page(width=800, height=600)
    pm = extract_page(d[0])
    chk = build_checks(pm, link_page(pm), Sheet())
    assert chk["n_pages"] == 2 and any("2 pages" in p for p in chk["problems"])


def test_duplicate_pos_rows_are_listed_in_their_own_section(page_builder):
    """The first duplicate wins the table row, so the later rows (and their
    remarks) must be shown somewhere or client feedback silently disappears."""
    from app.feedback.sheet import DuplicateRow
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build(), original_red=[])
    sheet = Sheet(rows={1: row(1)}, duplicate_pos=[1],
                  duplicate_rows=[DuplicateRow(4, 1, "Radius", "99", "0,1", "-0,1", "zweite Zeile")])
    lr = link_page(pm)
    md = table_md("P1", pm, lr, sheet, build_checks(pm, lr, sheet))
    assert "## duplicate Pos rows (later rows) (1)" in md
    assert "row 4" in md and "Pos 1" in md and "zweite Zeile" in md


def test_unverified_red_text_is_a_problem(page_builder):
    """With no original to compare, red drawing text may sit in the agent-readable
    output; an unclean run must stand out instead of passing quietly."""
    pm = extract_page(page_builder.balloon(1, (100, 100), (150, 90, 200, 110)).build())
    chk = build_checks(pm, link_page(pm), Sheet(rows={1: row(1)}))
    assert chk["red_text_unverified"] is True and any("original" in p for p in chk["problems"])


def test_a_tied_head_remark_shows_in_each_candidates_row(page_builder):
    """A tied arrow has no balloon_pos, so without this its remark vanished from
    the Pos rows; both candidate rows must show it, marked as a tie."""
    pm = extract_page(page_builder
                      .balloon(1, (100, 100), (150, 90, 200, 110))
                      .balloon(2, (130, 100), (150, 120, 200, 140))
                      .text((200, 60), "Welches?")
                      .arrow((200, 62), (115, 100)).build())
    lr = link_page(pm)
    rows = Sheet(rows={1: row(1), 2: row(2)})
    md = table_md("P1", pm, lr, rows, build_checks(pm, lr, rows))
    for pos in ("1", "2"):
        line = next(l for l in md.splitlines() if l.startswith(f"| {pos} |"))
        assert "Welches?" in line and "ambiguous (tied)" in line
