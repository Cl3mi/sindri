"""Client value conventions (feedback round 1, sub-project A).

The client's report macro reads O-TOL / U-TOL / nominal literally, so these
rules decide what each column MEANS. Design and the reasons for each rule:
docs/superpowers/specs/2026-11-27-value-conventions-design.md."""
import pytest

from app.pipeline import conventions as conv
from app.pipeline.parser import parse_value


def _cols(c):
    return (c.nominal, c.upper_tol, c.lower_tol)


def test_baseline_keeps_todays_radius_max():
    """BASELINE is the frozen pre-change behaviour; the reparse gate needs it
    to reproduce every dump predicted before this change."""
    c = parse_value("R0,5 MAX", conventions=conv.BASELINE)
    assert _cols(c) == ("0,5", "0", "")


def test_unknown_rule_name_is_refused():
    with pytest.raises(ValueError):
        parse_value("5", conventions=("no_such_rule",))


def test_number_pattern_matches_the_parsers():
    """conventions cannot import parser (parser imports it), so the token
    pattern is duplicated; this keeps the two from drifting."""
    from app.pipeline import parser
    assert conv._NUM_RE.pattern == parser._NUM_RE.pattern


# --- one printed tolerance: the other one is 0 (client rule 1) ---------------

def test_a_lone_negative_tolerance_goes_to_the_lower_column():
    """The bug the client saw: '5 -0,1' landed in O-TOL."""
    assert _cols(parse_value("5 -0,1")) == ("5", "0", "-0,1")


def test_a_lone_positive_tolerance_gets_a_zero_lower():
    assert _cols(parse_value("5 +0,1")) == ("5", "0,1", "0")
    assert _cols(parse_value("Ø5.5 +0.1")) == ("5,5", "0,1", "0")


def test_the_existing_plus_x_zero_shape_is_unchanged():
    assert _cols(parse_value("Ø6,6 +0,2 0")) == ("6,6", "0,2", "0")


def test_two_tolerances_and_symmetric_are_untouched():
    for text, expected in [("20 +0,2 -0,1", ("20", "0,2", "-0,1")),
                           ("20 -0,1 -0,2", ("20", "-0,1", "-0,2")),
                           ("20 +0,2 +0,1", ("20", "0,2", "0,1")),
                           ("20 ±0,1", ("20", "0,1", "-0,1"))]:
        assert _cols(parse_value(text)) == expected, text


def test_baseline_still_reproduces_the_old_upper_column():
    assert _cols(parse_value("5 -0,1", conventions=conv.BASELINE)) == (
        "5", "-0,1", "")


# --- edge break, ISO 13715: nominal 0 (client rule 4) -------------------------

def test_an_edge_break_has_nominal_zero():
    assert _cols(parse_value("-0,3")) == ("0", "0", "-0,3")
    assert _cols(parse_value("+0,3")) == ("0", "0,3", "0")


def test_an_edge_break_with_two_limits_places_each_by_sign():
    assert _cols(parse_value("-0,1 +0,3")) == ("0", "0,3", "-0,1")
    assert _cols(parse_value("+0,3 -0,1")) == ("0", "0,3", "-0,1")


def test_edge_break_and_single_tolerance_never_both_fire():
    """Disjoint by behaviour: for each input at most one of the two rules, run
    alone, changes what the empty rule set produces. Runs the real rules, so it
    fails if either one's guard drifts."""
    for text in ("-0,3", "+0,3", "-0,1 +0,3", "5 -0,1", "5 +0,1", "20 ±0,1",
                 "5 -0,1 0", "Ø6,6 +0,2 0"):
        base = _cols(parse_value(text, conventions=()))
        changed = [name for name in ("edge_break", "single_tolerance")
                   if _cols(parse_value(text, conventions=(name,))) != base]
        assert len(changed) <= 1, (text, changed)


def test_apply_accepts_a_generator_of_names():
    """The unknown-name check must not consume a one-shot iterable before the
    rules run."""
    c = parse_value("5 MAX", conventions=())
    conv.apply(c, "5 MAX", (n for n in ("max_limit",)))
    assert c.upper_tol == "0"


# --- MIN / MAX limits (client rule 2; MAX mirrors it) -------------------------

def test_a_min_dimension_has_lower_zero_and_open_upper():
    assert _cols(parse_value("5 MIN")) == ("5", "", "0")
    assert _cols(parse_value("Ø5 min.")) == ("5", "", "0")


def test_a_max_dimension_has_upper_zero_and_open_lower():
    assert _cols(parse_value("5 MAX")) == ("5", "0", "")
    assert _cols(parse_value("R0,5 MAX")) == ("0,5", "0", "")


def test_min_max_leave_a_printed_tolerance_alone():
    assert _cols(parse_value("5 +0,1 MIN")) == ("5", "0,1", "0")


def test_min_inside_a_word_does_not_fire():
    assert _cols(parse_value("5 MINUTEN")) == ("5", "", "")


# --- Angle is its own characteristic type (client rule 6) ---------------------

def test_a_degree_sign_makes_an_angle():
    c = parse_value("30° ±3°")
    assert c.char_type == "Angle"
    assert _cols(c) == ("30", "3", "-3")
    assert parse_value("45°").char_type == "Angle"


def test_a_diameter_with_a_degree_sign_stays_a_diameter():
    assert parse_value("Ø5 90°").char_type == "Diameter"


def test_baseline_keeps_angles_as_distance():
    assert parse_value("45°", conventions=conv.BASELINE).char_type == "Distance"


def test_a_chamfer_callout_is_not_an_angle():
    """'0,5x45°' is a leg length times an angle; its nominal is a length, so
    typing it Angle would label a length as an angle."""
    # nominals pin today's output: "45°x0,5" yields 45 (the first number), a
    # pre-existing gap that this rule does not address.
    for text, nominal in (("0,5x45°", "0,5"), ("3x45°", "3"),
                          ("1 x 45° -0,1", "1"), ("45°x0,5", "45")):
        c = parse_value(text)
        assert (c.char_type, c.nominal) == ("Distance", nominal), text


def test_a_count_of_angles_reads_as_a_chamfer_leg():
    """"2x 45°" -> Distance with nominal "2": a count of angles cannot be told
    apart from a chamfer leg of 2 by text alone (pre-existing count-prefix
    gap), so it is pinned as the chamfer reading rather than typed Angle."""
    c = parse_value("2x 45°")
    assert (c.char_type, c.nominal) == ("Distance", "2")


def test_plain_angles_stay_angles():
    assert parse_value("30° ±3°").char_type == "Angle"
    assert parse_value("45°").char_type == "Angle"


_BASELINE_CASES = [
    ('20', '', ('Distance', '20', '', '')),
    ('20 ±0,1', '', ('Distance', '20', '0,1', '-0,1')),
    ('Ø20 ±0,05', '', ('Diameter', '20', '0,05', '-0,05')),
    ('20 +0,2 -0,1', '', ('Distance', '20', '0,2', '-0,1')),
    ('20 -0,1 -0,2', '', ('Distance', '20', '-0,1', '-0,2')),
    ('20 +0,2 +0,1', '', ('Distance', '20', '0,2', '0,1')),
    ('5 -0,1', '', ('Distance', '5', '-0,1', '')),
    ('5 +0,1', '', ('Distance', '5', '0,1', '')),
    ('Ø5.5 +0.1', '', ('Diameter', '5,5', '0,1', '')),
    ('Ø6,6 +0,2 0', '', ('Diameter', '6,6', '0,2', '0')),
    ('-0,3', '', ('Distance', '-0,3', '-0,3', '')),
    ('+0,3', '', ('Distance', '0,3', '0,3', '')),
    ('-0,1 +0,3', '', ('Distance', '-0,1', '-0,1', '0,3')),
    ('5 MIN', '', ('Distance', '5', '', '')),
    ('Ø5 min.', '', ('Diameter', '5', '', '')),
    ('5 MAX', '', ('Distance', '5', '', '')),
    ('R0,5 MAX', '', ('Radius', '0,5', '0', '')),
    ('R2', '', ('Radius', '2', '', '')),
    ('R0,5 ±0,1', '', ('Radius', '0,5', '0,1', '-0,1')),
    ('Ø12', '', ('Diameter', '12', '', '')),
    ('30° ±3°', '', ('Distance', '30', '3', '-3')),
    ('45°', '', ('Distance', '45', '', '')),
    ('Ø5 90°', '', ('Diameter', '5', '', '')),
    ('0,5x45°', '', ('Distance', '0,5', '', '')),
    ('3x45°', '', ('Distance', '3', '', '')),
    ('(12)', '', ('Reference', '12', '', '')),
    ('5 +0,1 MIN', '', ('Distance', '5', '0,1', '')),
    ('⏥ 0,05', 'gdt', ('Flatness', '0', '0,05', '0')),
    ('⌓ 2 A B', 'gdt', ('Flatness', '0', '2', '0')),
    ('⌖ Ø0,1 A B', 'gdt', ('Position', '0', '0,1', '0')),
    ('Ø0,1 A', 'gdt', ('Position', '0', '0,1', '0')),
    ('Werkstoff 1.4301', 'material', ('Material', 'Werkstoff 1.4301', '', '')),
    ('Ra 1,6', 'note', ('Note', 'Ra 1,6', '', '')),
    ('Entgraten', 'note', ('Note', 'Entgraten', '', '')),
    ('20', 'theoretical', ('Theoretical', '20', '', '')),
    ('[20]', 'theoretical', ('Theoretical', '20', '', '')),
    ('', '', ('Distance', '', '', '')),
    ('5 MINUTEN', '', ('Distance', '5', '', '')),
]


@pytest.mark.parametrize("text,hint,expected", _BASELINE_CASES)
def test_baseline_reproduces_the_old_parser_on_representative_shapes(
        text, hint, expected):
    """Pins the frozen pre-change parse (expected values generated once by
    running parser.py from commit 79e9fcd). Stored dumps and the reparse gate
    depend on BASELINE reproducing it exactly."""
    c = parse_value(text, hint, conventions=conv.BASELINE)
    assert (c.char_type, c.nominal, c.upper_tol, c.lower_tol) == expected


def test_surface_profile_is_a_gdt_path_rule_only():
    """BASELINE must reproduce the old parser, which did not know the symbol;
    the rule runs only on the GD&T path and never on a plain dimension."""
    assert parse_value("⌓ 2 A B", "gdt", conventions=()).char_type == "Flatness"
    assert parse_value("⌓ 2 A B", "gdt").char_type == conv.SURFACE_PROFILE
    # a dimension-path read must never run a GD&T rule
    assert parse_value("5 ⌓", conventions=("surface_profile",)).char_type == "Distance"
    assert parse_value("⏥ 0,05", "gdt", conventions=("max_limit",)).char_type == "Flatness"
