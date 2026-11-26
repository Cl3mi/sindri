from app.feedback.crosses import find_crosses
from app.feedback.model import Mark


def L(id, a, b):
    return Mark(id, "line", [a, b], (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])))


def test_two_lines_crossing_mid_way_are_one_cross():
    """An X is the client's 'discard this balloon'; it must be one cross, not two stray lines."""
    crosses, rest = find_crosses([L("m1", (0, 0), (20, 20)), L("m2", (20, 0), (0, 20))])
    assert [c.mark_ids for c in crosses] == [["m1", "m2"]] and rest == []
    assert crosses[0].rect == (0, 0, 20, 20)


def test_a_t_or_l_junction_is_not_a_cross():
    """A T-junction is a leader touching a line, not a discard mark; calling it a cross would discard balloons the client never crossed out."""
    # m2 meets m1 at m2's END: a leader touching a line, not an X
    crosses, rest = find_crosses([L("m1", (0, 10), (20, 10)), L("m2", (10, 10), (10, 30))])
    assert crosses == [] and len(rest) == 2


def test_parallel_lines_are_not_a_cross():
    """Parallel lines never intersect; they must not be paired into a phantom discard."""
    crosses, _ = find_crosses([L("m1", (0, 0), (20, 0)), L("m2", (0, 5), (20, 5))])
    assert crosses == []


def test_two_stroke_ink_x_is_a_cross_and_one_stroke_ink_is_not():
    """Freehand X marks arrive as one ink annotation with two strokes; a single squiggle is a frame, not a discard."""
    x = Mark("m1", "ink", [], (0, 0, 20, 20), [[(0, 0), (20, 20)], [(20, 0), (0, 20)]])
    squiggle = Mark("m2", "ink", [], (50, 50, 70, 70), [[(50, 50), (70, 70)]])
    crosses, rest = find_crosses([x, squiggle])
    assert [c.mark_ids for c in crosses] == [["m1"]] and [m.id for m in rest] == ["m2"]


def test_a_third_line_is_left_over():
    """Marks not consumed by a cross must stay available to later linking rules instead of vanishing."""
    crosses, rest = find_crosses([L("m1", (0, 0), (20, 20)), L("m2", (20, 0), (0, 20)),
                                  L("m3", (100, 0), (100, 50))])
    assert len(crosses) == 1 and [m.id for m in rest] == ["m3"]


def test_two_leaders_crossing_each_other_are_not_a_cross():
    """Two leaders from remarks can cross on the page; reading that as an X would silently discard two balloons the client never crossed out."""
    from app.feedback.model import Comment
    comments = [Comment("c1", "a", (10, 10, 80, 22)), Comment("c2", "b", (10, 200, 80, 212))]
    crosses, rest = find_crosses([L("m1", (82, 16), (192, 198)), L("m2", (82, 206), (192, 22))], comments)
    assert crosses == [] and len(rest) == 2


def test_a_very_lopsided_pair_is_not_a_cross():
    """A hand-drawn X has two strokes of similar size; a tiny tick over a long line is a leader touching something."""
    crosses, _ = find_crosses([L("m1", (0, 0), (100, 100)), L("m2", (52, 48), (48, 52))])
    assert crosses == []


def test_two_nearly_parallel_lines_are_not_a_cross():
    """Lines meeting at a shallow angle are one stroke retraced, not an X; an X's arms are clearly apart."""
    crosses, _ = find_crosses([L("m1", (0, 0), (100, 10)), L("m2", (0, 10), (100, 0))])
    assert crosses == []


def test_ink_x_whose_stroke_ends_at_a_remark_is_not_a_cross():
    """A two-stroke ink drawn from a remark to its target (one stroke each way)
    is a leader pair, not an X; the line-pair rule already knows this, and the
    ink path must not silently discard a balloon the client never crossed out."""
    from app.feedback.model import Comment
    ink = Mark("m1", "ink", [], (0, 0, 20, 20), [[(0, 0), (20, 20)], [(20, 0), (0, 20)]])
    comments = [Comment("c1", "r", (22, 22, 60, 34))]   # (20, 20) is 2 pt from its bbox
    crosses, rest = find_crosses([ink], comments)
    assert crosses == [] and [m.id for m in rest] == ["m1"]
    far = [Comment("c1", "r", (200, 200, 260, 212))]
    assert len(find_crosses([ink], far)[0]) == 1
