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
    """Disjoint by construction: single_tolerance needs a nominal, edge_break
    needs none. Checked on every shape this file uses."""
    for text in ("-0,3", "+0,3", "-0,1 +0,3", "5 -0,1", "5 +0,1", "20 ±0,1"):
        signed, unsigned = conv._split(text)
        fires_single = "±" not in text and len(signed) == 1 and bool(unsigned)
        fires_edge = "±" not in text and bool(signed) and not unsigned
        assert not (fires_single and fires_edge), text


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
    for text in ("0,5x45°", "3x45°", "1 x 45° -0,1", "45°x0,5"):
        assert parse_value(text).char_type == "Distance", text


def test_plain_angles_stay_angles():
    assert parse_value("30° ±3°").char_type == "Angle"
    assert parse_value("45°").char_type == "Angle"
