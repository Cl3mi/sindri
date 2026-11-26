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
