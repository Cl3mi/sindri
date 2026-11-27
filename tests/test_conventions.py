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
