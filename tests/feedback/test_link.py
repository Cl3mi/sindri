from app.feedback.link import link_page
from app.feedback.model import Balloon, Comment, Mark, PageMarks


def B(pos, x, y, leader_end=None):
    return Balloon(pos, (x, y), 9.0, leader_end)


def C(id, bbox, text="remark"):
    return Comment(id, text, bbox)


def M(id, kind, points=(), rect=None, strokes=()):
    pts = list(points)
    if rect is None:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        rect = (min(xs), min(ys), max(xs), max(ys))
    return Mark(id, kind, pts, rect, [list(s) for s in strokes])


def run(comments=(), balloons=(), marks=()):
    return link_page(PageMarks(list(comments), list(balloons), list(marks)))


def by_method(res, method):
    return [l for l in res.links if l.method == method]


# --- rule 2: crosses -------------------------------------------------------

def test_cross_over_a_balloon_discards_it():
    """A crossed-out balloon is the client's 'delete this one'; it is a verdict, so it needs no remark and is never 'unresolved'."""
    res = run(balloons=[B(7, 100, 100), B(8, 300, 300)],
              marks=[M("m1", "line", [(90, 90), (110, 110)]), M("m2", "line", [(110, 90), (90, 110)])])
    (l,) = by_method(res, "cross")
    assert (l.balloon_pos, l.verdict, l.mark_ids) == ([7], "discard", ["m1", "m2"])
    assert l.id not in res.unresolved


def test_cross_over_no_balloon_marks_an_ignored_region():
    """A cross on empty drawing means 'ignore this area'; discarding a far-away balloon instead would silently drop a good value."""
    res = run(balloons=[B(7, 100, 100)],
              marks=[M("m1", "line", [(390, 390), (410, 410)]), M("m2", "line", [(410, 390), (390, 410)])])
    (l,) = by_method(res, "cross")
    assert (l.balloon_pos, l.verdict) == ([], "ignore_region")


# --- rule 3: arrows --------------------------------------------------------

def test_arrow_from_a_remark_to_a_balloon():
    """The arrow is the client's explicit tie of a remark to a balloon, the most reliable signal there is."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 200, 200)],
              marks=[M("m1", "arrow", [(82, 20), (190, 195)])])
    (l,) = by_method(res, "arrow")
    assert (l.comment_id, l.balloon_pos) == ("c1", [7])


def test_arrow_into_a_frame_links_every_balloon_in_it():
    """A remark pointing at a framed group applies to every balloon in the frame, not just the one nearest the arrow head."""
    res = run(comments=[C("c1", (10, 10, 80, 22))],
              balloons=[B(3, 210, 210), B(4, 240, 240), B(9, 500, 500)],
              # head at (250,205): inside the frame, > 12 pt from both balloon rims
              marks=[M("m1", "arrow", [(82, 20), (250, 205)]),
                     M("m2", "rect", rect=(195, 195, 260, 260))])
    (l,) = by_method(res, "arrow")
    assert (l.comment_id, l.mark_ids, l.balloon_pos) == ("c1", ["m1", "m2"], [3, 4])


def test_arrow_into_empty_space_is_a_region():
    """An arrow that lands on no balloon is about a spot on the drawing; keeping its coordinates lets a human look there."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 500, 500)],
              marks=[M("m1", "arrow", [(82, 20), (300, 300)])])
    (l,) = by_method(res, "arrow")
    assert l.balloon_pos == [] and l.region == (300, 300, 300, 300)


def test_arrow_without_a_remark_at_its_tail_is_unresolved():
    """An arrow with no remark behind it carries no message; it must be flagged for the operator, not silently accepted."""
    res = run(balloons=[B(7, 200, 200)], marks=[M("m1", "arrow", [(20, 20), (190, 195)])])
    (l,) = by_method(res, "arrow")
    assert l.comment_id is None and l.id in res.unresolved


# --- rule 4: leaders -------------------------------------------------------

def test_leader_from_a_remark_to_a_balloon():
    """A plain line from a remark to a balloon is the client's hand-drawn tie, same meaning as an arrow."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 200, 200)],
              marks=[M("m1", "line", [(82, 16), (192, 196)])])
    (l,) = by_method(res, "leader")
    assert (l.comment_id, l.balloon_pos) == ("c1", [7])


def test_leader_from_a_remark_to_a_frame_chains_to_its_balloons():
    """A remark led into a frame describes the whole framed group; stopping at the frame would lose the balloons."""
    # balloon moved (220,220) -> (240,240): at 16 pt from the rim it now counts as pointed at directly (reach 20)
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(3, 240, 240)],
              marks=[M("m1", "line", [(82, 16), (200, 205)]),
                     M("m2", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "leader")
    assert (l.comment_id, l.mark_ids, l.balloon_pos) == ("c1", ["m1", "m2"], [3])


def test_a_line_touching_no_remark_is_unused():
    """A stray line that ties nothing must be reported as unused so the operator sees what the reader ignored."""
    res = run(balloons=[B(7, 500, 500)], marks=[M("m1", "line", [(10, 300), (60, 300)])])
    assert res.unused_marks == ["m1"]


# --- rule 5: frames --------------------------------------------------------

def test_frame_holds_a_balloon_whose_leader_points_into_it():
    """Our balloon sits outside the dimension it measures and only its leader enters the frame; centre-only containment would miss it."""
    res = run(comments=[C("c1", (200, 170, 260, 182))],
              balloons=[B(5, 150, 220, leader_end=(210, 220))],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "nearest_unique")
    assert (l.comment_id, l.balloon_pos) == ("c1", [5])


def test_circle_frame_ignores_a_balloon_in_its_bbox_corner():
    """A circle's bounding box has corners the client never enclosed; a balloon there was not circled."""
    res = run(comments=[C("c1", (200, 170, 260, 182))], balloons=[B(5, 202, 202)],
              marks=[M("m1", "circle", rect=(200, 200, 260, 260))])
    assert by_method(res, "nearest_unique")[0].balloon_pos == []


def test_two_remarks_nearly_equidistant_from_a_frame_are_ambiguous():
    """Guessing between two equally close remarks would attach the wrong complaint to a balloon; record the tie instead."""
    res = run(comments=[C("c1", (200, 180, 260, 190)), C("c2", (270, 210, 330, 222))],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "ambiguous")
    assert l.candidates == ["c1", "c2"] and l.comment_id is None and l.id in res.unresolved


def test_frame_with_no_remark_nearby_is_unresolved():
    """A frame with no remark in reach carries no message and needs a human, so it must be listed as unresolved."""
    res = run(comments=[C("c1", (600, 600, 650, 612))], marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "no_remark")
    assert l.id in res.unresolved


def test_frame_with_no_balloon_is_a_region():
    """A frame around no balloon marks a missed dimension; it must survive as a region rather than be dropped."""
    res = run(comments=[C("c1", (200, 180, 260, 190))], balloons=[B(9, 500, 500)],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    (l,) = by_method(res, "nearest_unique")
    assert l.balloon_pos == [] and l.region == (200, 200, 260, 260)


def test_a_remark_tied_by_an_arrow_is_not_also_the_nearest_for_another_frame():
    """A remark already tied by an arrow must not be reused by proximity, or one comment would describe two things."""
    res = run(comments=[C("c1", (200, 180, 260, 190))], balloons=[B(7, 400, 400)],
              marks=[M("m1", "arrow", [(230, 192), (395, 395)]),
                     M("m2", "rect", rect=(200, 200, 260, 260))])
    assert by_method(res, "arrow")[0].comment_id == "c1"
    assert by_method(res, "no_remark")[0].mark_ids == ["m2"]


# --- rule 6: leftover remarks ----------------------------------------------

def test_lone_remark_next_to_exactly_one_balloon():
    """A remark with no marks that sits beside a single balloon almost certainly describes it."""
    res = run(comments=[C("c1", (215, 195, 280, 207))], balloons=[B(7, 200, 200), B(8, 500, 500)])
    (l,) = by_method(res, "nearest_balloon")
    assert (l.comment_id, l.balloon_pos) == ("c1", [7])


def test_remark_between_two_balloons_is_unanchored():
    """With two balloons in reach, picking one would be a guess; an unanchored remark is honest and is not an error."""
    res = run(comments=[C("c1", (215, 195, 280, 207))], balloons=[B(7, 200, 200), B(8, 295, 200)])
    (l,) = by_method(res, "unanchored")
    assert l.balloon_pos == [] and l.id not in res.unresolved


def test_every_remark_ends_up_in_some_link_even_after_a_tie():
    """No client remark may vanish from the output, including the ones a tie left without a frame."""
    res = run(comments=[C("c1", (200, 180, 260, 190)), C("c2", (270, 210, 330, 222))],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    assert {l.comment_id for l in res.links if l.comment_id} == {"c1", "c2"}


# --- review fixes ----------------------------------------------------------

def test_two_crossing_leaders_stay_two_leaders():
    """A WRONG link is worse than an unresolved one: crossing leaders must each keep their own balloon, not become a discard."""
    res = run(comments=[C("c1", (10, 10, 80, 22)), C("c2", (10, 200, 80, 212))],
              balloons=[B(7, 200, 200), B(8, 200, 20)],
              marks=[M("m1", "line", [(82, 16), (192, 198)]), M("m2", "line", [(82, 206), (192, 22)])])
    assert by_method(res, "cross") == []
    assert sorted((l.comment_id, tuple(l.balloon_pos)) for l in by_method(res, "leader")) == [("c1", (7,)), ("c2", (8,))]


def test_leader_to_empty_space_is_a_region_not_a_nearby_balloon():
    """A remark the client led to a spot with no balloon is about that spot; falling through to 'nearest balloon' would pin it on the wrong balloon."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(5, 100, 16)],
              marks=[M("m1", "line", [(82, 16), (300, 300)])])
    (l,) = by_method(res, "leader")
    assert (l.comment_id, l.balloon_pos, l.region) == ("c1", [], (300, 300, 300, 300))
    assert by_method(res, "nearest_balloon") == [] and res.unused_marks == []


def test_a_line_lying_on_its_own_remark_is_unused():
    """An underline of a remark leads nowhere; it must not be reported as a pointer to a region."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], marks=[M("m1", "line", [(12, 24), (78, 24)])])
    assert res.unused_marks == ["m1"] and by_method(res, "leader") == []


def test_arrow_head_between_two_packed_balloons_is_ambiguous():
    """Choosing the marginally nearer of two balloons would attach the remark to the wrong one; both are recorded and the link is left for a human."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(3, 200, 200), B(4, 225, 200)],
              marks=[M("m1", "arrow", [(82, 20), (212.5, 200)])])
    (l,) = by_method(res, "arrow")
    assert (l.balloon_pos, l.ambiguous, l.balloon_candidates) == ([], True, [3, 4])
    assert l.comment_id == "c1" and l.id in res.unresolved


def test_leader_end_between_two_packed_balloons_is_ambiguous():
    """Leaders end at balloons just like arrows do, so they need the same refusal to guess between two close ones."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(3, 200, 200), B(4, 225, 200)],
              marks=[M("m1", "line", [(82, 16), (212.5, 200)])])
    (l,) = by_method(res, "leader")
    assert (l.balloon_pos, l.ambiguous, l.balloon_candidates) == ([], True, [3, 4])


def test_head_inside_a_balloon_rim_wins_over_a_close_neighbour():
    """A head that lands on a balloon is unambiguous even if another balloon is also near; refusing would throw away the clearest tie there is."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(3, 200, 200), B(4, 215, 200)],
              marks=[M("m1", "arrow", [(82, 20), (204, 200)])])
    (l,) = by_method(res, "arrow")
    assert l.balloon_pos == [3] and not l.ambiguous


def test_two_frames_claiming_the_same_remark_are_both_ambiguous():
    """One remark cannot be proven to describe two different frames; assigning it to both would put a wrong link in the table."""
    res = run(comments=[C("c1", (100, 90, 160, 100))], balloons=[B(1, 120, 130), B(2, 190, 130)],
              marks=[M("m1", "rect", rect=(100, 110, 160, 160)), M("m2", "rect", rect=(165, 110, 225, 160))])
    ls = [l for l in res.links if l.mark_ids in (["m1"], ["m2"])]
    assert len(ls) == 2
    assert all(l.method == "ambiguous" and l.ambiguous and l.comment_id is None and l.candidates == ["c1"] for l in ls)
    assert all(l.id in res.unresolved for l in ls)


def test_a_candidate_of_an_ambiguous_link_is_never_pinned_on_a_balloon():
    """A remark still in play for an unresolved frame must stay visibly unanchored; a nearest_balloon link would make it look settled."""
    res = run(comments=[C("c1", (200, 180, 260, 190)), C("c2", (270, 210, 330, 222))],
              balloons=[B(9, 345, 216)],
              marks=[M("m1", "rect", rect=(200, 200, 260, 260))])
    assert by_method(res, "nearest_balloon") == []
    assert sorted(l.comment_id for l in by_method(res, "unanchored")) == ["c1", "c2"]


def test_remark_with_only_a_distant_balloon_is_unanchored():
    """Within 40 pt is too loose for a remark with no mark at all; a balloon 30 pt off is as likely to be a neighbour's as its subject."""
    res = run(comments=[C("c1", (215, 195, 280, 207))], balloons=[B(7, 280 + 9 + 30, 200)])
    assert by_method(res, "nearest_balloon") == [] and len(by_method(res, "unanchored")) == 1


def test_leftover_remark_needs_a_clear_runner_up_gap_not_just_a_cutoff():
    """A second balloon only slightly farther makes 'nearest' a coin toss that must not become a link."""
    res = run(comments=[C("c1", (215, 195, 280, 207))], balloons=[B(7, 200, 200), B(8, 200, 213)])
    assert by_method(res, "nearest_balloon") == [] and len(by_method(res, "unanchored")) == 1


def test_arrow_into_nested_frames_lands_in_the_innermost():
    """The client circles a group then boxes one item inside it; taking the outer frame would tie the remark to balloons it was not about."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], # balloon 1 moved (120,120) -> (106,106): 12 pt from the rim of the old spot now counts as pointed at directly (reach 20)
              balloons=[B(1, 106, 106), B(2, 250, 250)],
              marks=[M("m1", "rect", rect=(100, 100, 300, 300)),
                     M("m2", "rect", rect=(105, 105, 140, 140)),
                     M("m3", "arrow", [(82, 20), (135, 135)])])
    (l,) = by_method(res, "arrow")
    assert (l.mark_ids, l.balloon_pos) == (["m3", "m2"], [1])


# --- reader-rule fixes (first real run) --------------------------------------

def test_arrow_tail_at_the_clients_text_box_frame_attaches_to_the_remark():
    """Measured: real tails start 6.7-10.8 pt from the text, at the client's text-box frame, so a 6 pt touch lost the remark."""
    res = run(comments=[C("c1", (100, 100, 200, 112))], balloons=[B(7, 300, 300)],
              marks=[M("m1", "arrow", [(210, 106), (295, 295)])])
    (l,) = by_method(res, "arrow")
    assert l.comment_id == "c1" and not l.ambiguous


def test_arrow_tail_equally_near_two_remarks_is_ambiguous():
    """A tail 8 pt from each of two remarks cannot choose; a wrong remark on a balloon is worse than an unresolved link."""
    res = run(comments=[C("c1", (100, 100, 200, 112)), C("c2", (100, 128, 200, 140))],
              balloons=[B(7, 300, 300)], marks=[M("m1", "arrow", [(150, 120), (295, 295)])])
    (l,) = by_method(res, "arrow")
    assert l.comment_id is None and l.ambiguous and l.candidates == ["c1", "c2"] and l.id in res.unresolved


def test_leader_remark_end_reaches_the_text_box_frame_too():
    """Leaders are drawn from the same text-box frame as arrows, so they share the reach."""
    res = run(comments=[C("c1", (100, 100, 200, 112))], balloons=[B(7, 300, 300)],
              marks=[M("m1", "line", [(210, 106), (295, 295)])])
    (l,) = by_method(res, "leader")
    assert l.comment_id == "c1"


def test_arrow_head_pointing_at_the_dimension_links_the_balloon_by_its_callout():
    """Measured: heads point at the dimension our balloon calls out (18.8-25 pt from its leader end), not at the balloon (16 pt off the rim)."""
    res = run(comments=[C("c1", (10, 10, 80, 22))], balloons=[B(7, 300, 300, leader_end=(360, 300))],
              marks=[M("m1", "arrow", [(82, 20), (360, 322)])])
    (l,) = by_method(res, "arrow")
    assert l.balloon_pos == [7] and not l.ambiguous


def test_arrow_head_nearly_equally_near_two_callouts_is_ambiguous():
    """23 pt vs 25 pt from two callouts is a coin toss; a wrong balloon is worse than an unresolved link."""
    res = run(comments=[C("c1", (10, 10, 80, 22))],
              balloons=[B(1, 500, 450, leader_end=(500, 500)), B(2, 548, 450, leader_end=(548, 500))],
              marks=[M("m1", "arrow", [(82, 20), (523, 500)])])
    (l,) = by_method(res, "arrow")
    assert (l.balloon_pos, l.ambiguous, l.balloon_candidates) == ([], True, [1, 2])


def _x(x0, y0, x1, y1):
    return [M("m1", "line", [(x0, y0), (x1, y1)]), M("m2", "line", [(x1, y0), (x0, y1)])]


def test_small_cross_discards_only_balloons_a_stroke_touches():
    """Measured: true hits sit 0.2-4.4 pt from a stroke, over-discarded neighbours 17-22 pt; a small X's bbox must not catch them."""
    res = run(balloons=[B(1, 115, 115), B(2, 115, 90)], marks=_x(90, 90, 140, 140))
    (l,) = by_method(res, "cross")
    assert (l.balloon_pos, l.verdict) == ([1], "discard")


def test_large_cross_keeps_the_bbox_rule():
    """A deliberate big X over a table means everything under it; only small crosses are balloon marks."""
    res = run(balloons=[B(1, 200, 30), B(2, 200, 270), B(3, 30, 150)], marks=_x(0, 0, 400, 300))
    (l,) = by_method(res, "cross")
    assert l.balloon_pos == [1, 2, 3]


def _ink(id, strokes):
    pts = [p for s in strokes for p in s]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return Mark(id, "ink", pts, (min(xs), min(ys), max(xs), max(ys)), [list(s) for s in strokes])


def test_closed_freehand_loop_is_a_frame():
    """A loop the client closed encloses what they meant; it must still frame its balloon."""
    loop = [(100, 100), (200, 100), (200, 200), (100, 200), (101, 101)]
    res = run(comments=[C("c1", (100, 60, 200, 72))], balloons=[B(5, 150, 150)], marks=[_ink("m1", [loop])])
    (l,) = by_method(res, "nearest_unique")
    assert l.balloon_pos == [5]


def test_open_ink_stroke_is_not_a_frame():
    """Measured: open strokes (underlines, arcs) have a start-end gap of 50-98% of their bbox diagonal; treating them as frames links every balloon in their bbox."""
    arc = [(100, 100), (150, 90), (200, 100), (210, 150), (200, 200)]
    res = run(comments=[C("c1", (100, 60, 200, 72))], balloons=[B(5, 150, 150)], marks=[_ink("m1", [arc])])
    assert res.unused_marks == ["m1"] and res.links[-1].balloon_pos == [] and all(5 not in l.balloon_pos for l in res.links)


def test_tiny_rect_is_a_stray_click_not_a_frame():
    """Measured: a 4x6 pt rectangle is an accidental click; as a frame it would take the nearest remark."""
    res = run(comments=[C("c1", (100, 60, 200, 72))], marks=[M("m1", "rect", rect=(100, 80, 104, 86))])
    assert res.unused_marks == ["m1"] and by_method(res, "no_remark") == []


def test_cross_takes_a_remark_29_pt_away():
    """Measured: the one real remark on a cross sits 29 pt off; the verdict stays discard and the remark is no longer orphaned."""
    res = run(comments=[C("c1", (169, 100, 230, 112))], balloons=[B(1, 115, 115)],
              marks=_x(90, 90, 140, 140))
    (l,) = by_method(res, "cross")
    assert l.comment_id == "c1" and l.verdict == "discard"
    assert by_method(res, "unanchored") == [] and by_method(res, "nearest_balloon") == []


def test_cross_ignores_a_remark_60_pt_away():
    """Every other cross had its nearest remark 53+ pt off; claiming those would put unrelated complaints on a discard."""
    res = run(comments=[C("c1", (200, 100, 260, 112))], balloons=[B(1, 115, 115)],
              marks=_x(90, 90, 140, 140))
    (l,) = by_method(res, "cross")
    assert l.comment_id is None


def test_cross_between_two_equal_remarks_is_ambiguous():
    """Two remarks equally near cannot be told apart; the tie is recorded, never guessed."""
    res = run(comments=[C("c1", (100, 60, 160, 72)), C("c2", (100, 158, 160, 170))],
              marks=_x(90, 90, 140, 140))
    (l,) = by_method(res, "cross")
    assert l.comment_id is None and l.ambiguous and l.candidates == ["c1", "c2"] and l.id in res.unresolved


def test_cross_does_not_take_a_remark_a_frame_claimed():
    """A remark the frame stage already settled on is not up for a cross."""
    res = run(comments=[C("c1", (169, 100, 230, 112))], balloons=[B(1, 115, 115)],
              marks=_x(90, 90, 140, 140) + [M("m3", "rect", rect=(169, 120, 230, 180))])
    assert by_method(res, "cross")[0].comment_id is None
