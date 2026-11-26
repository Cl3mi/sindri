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
