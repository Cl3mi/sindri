import pytest

from app.feedback.extract import extract_page


def test_stacked_red_lines_merge_into_one_remark(page_builder):
    """A multi-line note must stay one remark, or its lines would be linked to different marks."""
    page = page_builder.text((300, 300), "Toleranz\nfehlt").build()
    pm = extract_page(page)
    assert [c.text for c in pm.comments] == ["Toleranz\nfehlt"]
    assert pm.comments[0].n_spans == 2 and pm.n_red_spans == 2


def test_spans_on_one_line_join_with_a_space(page_builder):
    """Words the client typed separately on one line are one sentence, not two remarks."""
    page = page_builder.text((300, 300), "Wert").text((330, 300), "falsch").build()
    assert [c.text for c in extract_page(page).comments] == ["Wert falsch"]


def test_distant_remarks_stay_separate_and_are_numbered_top_down(page_builder):
    """Unrelated remarks must not merge, and stable top-down ids keep reports comparable."""
    page = page_builder.text((300, 400), "unten").text((300, 100), "oben").build()
    pm = extract_page(page)
    assert [(c.id, c.text) for c in pm.comments] == [("c1", "oben"), ("c2", "unten")]


def test_drawing_text_in_other_colours_is_never_a_remark(page_builder):
    """Only red text is the client's; reading drawing text would leak it into the report."""
    page = page_builder.text((300, 300), "GEHEIM 42,5", color=(0, 0, 0)).build()
    pm = extract_page(page)
    assert pm.comments == [] and pm.n_red_spans == 0


def test_balloon_number_centre_and_leader_end_come_back(page_builder):
    """Linking by leader needs the exporter's own geometry recovered from the returned file."""
    # Exporter: circle (radius scaled by sheet size) around (100,100), leader to 2.5pt short of box x0=150.
    page = page_builder.balloon(7, (100, 100), (150, 90, 200, 110)).build()
    (b,) = extract_page(page).balloons
    # The sheet is 800x600, so the real renderer scales the balloon (F2).
    from app.pipeline.balloon_style import style_for_page
    assert b.pos == 7 and abs(b.radius - style_for_page(600).radius_pt) < 0.5
    assert abs(b.centre[0] - 100) < 0.5 and abs(b.centre[1] - 100) < 0.5
    assert abs(b.leader_end[0] - 147.5) < 0.6 and abs(b.leader_end[1] - 100) < 0.6


def test_balloon_without_leader_and_two_digit_numbers(page_builder):
    """A balloon sitting on its target has no leader; claiming one would link it to a phantom."""
    # box around the centre -> the exporter draws no leader
    page = page_builder.balloon(12, (300, 300), (290, 290, 310, 310)).build()
    (b,) = extract_page(page).balloons
    assert b.pos == 12 and b.leader_end is None


def test_black_digits_are_not_balloons(page_builder):
    """Dimension digits on the drawing are not our balloons; counting them would invent positions."""
    page = page_builder.text((300, 300), "42", color=(0, 0, 0)).build()
    assert extract_page(page).balloons == []


def test_arrow_points_are_tail_then_head_whichever_end_has_the_head(page_builder):
    """Linking follows the arrow head, so direction must not depend on how the client drew it."""
    page = (page_builder.arrow((10, 10), (100, 50))
            .line((200, 10), (300, 50), start_head=True).build())
    a, b = extract_page(page).marks
    assert (a.kind, a.points) == ("arrow", [(10, 10), (100, 50)])
    assert (b.kind, b.points) == ("arrow", [(300, 50), (200, 10)])


def test_plain_line_rect_circle_ink(page_builder):
    """Each markup shape links by a different rule, so the kind must survive extraction."""
    page = (page_builder.line((10, 10), (50, 10)).rect((100, 100, 150, 150))
            .circle((200, 200, 260, 240)).ink([[(400, 100), (440, 140)], [(440, 100), (400, 140)]])
            .build())
    marks = extract_page(page).marks
    assert [m.kind for m in marks] == ["line", "rect", "circle", "ink"]
    ink = marks[3]
    assert len(ink.strokes) == 2 and len(ink.points) == 4


def test_non_red_annotations_are_listed_unused_and_counted(page_builder):
    """Every annotation must be accounted for, or a silently skipped one looks like a missing mark."""
    page = page_builder.rect((100, 100, 150, 150), color=(0, 0, 1)).rect((200, 200, 250, 250)).build()
    pm = extract_page(page)
    assert [m.kind for m in pm.marks] == ["rect"]
    assert pm.unused_annots == ["a1:Square"] and pm.n_annots == 2


def test_grey_annotation_is_listed_unused_without_crashing(page_builder):
    """Annotation colours come in 1, 3 or 4 components; one grey stroke must not abort the page."""
    page = page_builder.rect((100, 100, 150, 150), color=[0.5]).build()
    pm = extract_page(page)
    assert pm.marks == [] and pm.unused_annots == ["a1:Square"]


def test_cmyk_red_annotation_is_a_mark(page_builder):
    """A client's CMYK red is still their markup; reading it as 'not red' would drop their remark's anchor."""
    page = page_builder.rect((100, 100, 150, 150), color=[0, 1, 1, 0]).build()
    assert [m.kind for m in extract_page(page).marks] == ["rect"]


def test_annotation_without_stroke_colour_is_listed_unused(page_builder):
    """An annotation with no stroke has no colour to judge; it must be accounted for, not crash."""
    page = page_builder.rect((100, 100, 150, 150), color=None).build()
    pm = extract_page(page)
    assert pm.marks == [] and pm.unused_annots == ["a1:Square"]


def test_cyan_digits_are_not_balloons(page_builder):
    """Cyan is a common CAD layer colour; counting it as our blue would invent balloons."""
    page = page_builder.text((300, 300), "42", color=(0, 1, 1)).build()
    assert extract_page(page).balloons == []


@pytest.mark.parametrize("r", [7, 9, 13.5])
def test_balloons_are_found_across_the_scaled_radius_range(page_builder, r):
    """Since F2 our balloons are 9 pt x a factor in [0.75, 2]; the reader cannot
    import app.pipeline, so it accepts the range. 9 pt is the pre-F2 style."""
    pm = extract_page(page_builder.blue_circle((300, 300), r, "5").build())
    assert len(pm.balloons) == 1 and abs(pm.balloons[0].radius - r) < 0.5


def test_blue_digit_in_a_circle_of_the_wrong_size_is_unmatched(page_builder):
    """Only a circle inside the scaled radius range is our balloon; a lookalike must be counted, not guessed at."""
    page = page_builder.blue_circle((300, 300), 30, "5").build()
    pm = extract_page(page)
    assert pm.balloons == [] and pm.unmatched_blue_digits == 1


def test_superscript_digit_is_not_a_balloon_number(page_builder):
    """'²'.isdigit() is True but int('²') raises; a stray superscript must not abort the page."""
    page = page_builder.text((300, 300), "²", color=(0.0, 0.3, 0.8)).build()
    assert extract_page(page).balloons == []


def test_a_leaderless_balloon_does_not_steal_a_neighbours_leader(page_builder):
    """A leader ending beside another balloon's rim belongs to its own balloon, or the wrong position gets linked."""
    page = (page_builder.balloon(1, (100, 100), (195, 90, 240, 110))
            .balloon(2, (192, 109), (182, 99, 202, 119)).build())
    by_pos = {b.pos: b for b in extract_page(page).balloons}
    assert by_pos[2].leader_end is None
    assert abs(by_pos[1].leader_end[0] - 192.5) < 0.6 and abs(by_pos[1].leader_end[1] - 100) < 0.6


def test_double_headed_arrow_is_a_plain_line(page_builder):
    """With heads at both ends there is no direction to follow, so it must not pretend to point anywhere."""
    page = page_builder.line((10, 10), (100, 50), start_head=True, end_head=True).build()
    (m,) = extract_page(page).marks
    assert m.kind == "line" and m.points == [(10, 10), (100, 50)]


def test_red_text_that_is_also_on_the_original_is_drawing_content(page_builder):
    """Some drawings print red notes themselves. They are client DRAWING text, not
    remarks, and must never reach the output the agent reads; only a red span the
    original lacks (same text, same place) is the client's own."""
    from app.feedback.extract import red_spans
    import fitz
    page_builder.source_text((300, 300), "NOTE 5x")
    page_builder.text((300, 400), "falsch")
    original = fitz.open(page_builder.save_original(page_builder.tmp / "orig.pdf"))
    pm = extract_page(page_builder.build(), original_red=red_spans(original[0]))
    assert [c.text for c in pm.comments] == ["falsch"]
    assert pm.red_drawing_spans_dropped == 1 and pm.n_red_spans == 1
    assert pm.red_text_unverified is False


def test_without_an_original_red_text_is_flagged_unverified(page_builder):
    """With no original to compare against the tool cannot tell drawing text from
    remarks, so it must say so instead of implying the output is clean."""
    pm = extract_page(page_builder.text((300, 400), "falsch").build())
    assert pm.red_text_unverified is True and pm.red_drawing_spans_dropped == 0


def test_same_text_in_another_place_is_still_a_remark():
    """The client may retype a note that the drawing also has elsewhere; only the
    same text at the same spot (within 2 pt) is the drawing's own."""
    from app.feedback.extract import drop_drawing_spans
    fb = [("NOTE", (10, 10, 40, 20)), ("NOTE", (100, 100, 130, 110)), ("neu", (5, 5, 9, 9))]
    orig = [("NOTE", (11, 10, 41, 20))]
    kept, n = drop_drawing_spans(fb, orig)
    assert n == 1 and [t for t, _ in kept] == ["NOTE", "neu"] and kept[0][1][0] == 100


def test_reader_radius_range_matches_the_pipelines_style():
    """The reader cannot import app.pipeline, so BALLOON_RADIUS_RANGE restates
    the default radius and the clamp. If either side changes alone, the next
    feedback round stops finding our balloons; this fails first."""
    from app.feedback.extract import BALLOON_RADIUS_RANGE
    from app.pipeline.balloon_style import _CLAMP, _DEFAULTS
    r = _DEFAULTS["SINDRI_BALLOON_RADIUS_PT"]
    assert BALLOON_RADIUS_RANGE == (r * _CLAMP[0], r * _CLAMP[1])
