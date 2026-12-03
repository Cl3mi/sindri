"""Symbols in a manual scan (operator feedback 2026-12-03: "symbols like Ø
should adjust the characteristic"). parse_value is MEASURED pipeline code, so
the scan endpoint adapts the text around it -- normalising look-alike glyphs and
choosing the existing GD&T path -- instead of changing the parser."""
import pytest

from app.pipeline.scan_text import normalize_scan_text, scan_hint


@pytest.mark.parametrize("raw,expected", [
    ("ø12 +0.1 0", "Ø12 +0.1 0"),      # lowercase o-slash
    ("∅12", "Ø12"),                    # U+2205, what PaddleOCR emits
    ("⌀12", "Ø12"),                    # U+2300, the diameter sign proper
    ("Ø12", "Ø12"),
    ("⟂ 0.02", "⊥ 0.02"),              # U+27C2 -> the perpendicularity the parser knows
    ("R2 (2x)", "R2 (2x)"),
    ("", ""),
])
def test_look_alike_glyphs_become_the_ones_the_parser_knows(raw, expected):
    assert normalize_scan_text(raw) == expected


@pytest.mark.parametrize("text,hint", [
    ("⌖ 0.1 A", "gdt"),
    ("∥ 0.05", "gdt"),
    ("⊥ 0.02 B", "gdt"),
    ("⏥ 0.01", "gdt"),
    ("○ 0.01", "gdt"),
    ("Ø12", ""),
    ("R2 (2x)", ""),
    ("18 MIN", ""),
    ("", ""),
])
def test_a_gdt_symbol_routes_to_the_existing_gdt_path(text, hint):
    assert scan_hint(text) == hint


def test_an_angle_value_is_not_an_angularity_frame():
    """'∠45°' is a plain angle dimension (parser: Angle); '∠ 0.1 A' is an
    angularity frame. The degree sign is what tells them apart."""
    assert scan_hint("∠45°") == ""
    assert scan_hint("45°") == ""
    assert scan_hint("∠ 0.1 A") == "gdt"


# --- counts: "R6(2x)", "2x R2", "4x Ø5 +0.1 0" -------------------------------
# The client's rule is that a count belongs to the dimension beside it, and the
# export has no column for it, so the operator chose to carry it in the NOMINAL
# cell ("6 (2x)", 2026-12-03). parse_value mistakes a leading count for the
# nominal ('4x Ø5' parsed as Distance 4), so the count is split off first.
from app.pipeline.scan_text import split_count


@pytest.mark.parametrize("text,rest,count", [
    ("R6(2x)", "R6", "(2x)"),
    ("R2 (2x)", "R2", "(2x)"),
    ("R6 ( 2 X )", "R6", "(2x)"),
    ("Ø5 +0.1 0 2x", "Ø5 +0.1 0", "(2x)"),
    ("2x R2", "R2", "(2x)"),
    ("4x Ø5 +0.1 0", "Ø5 +0.1 0", "(4x)"),
    ("(3x) 12 ±0.1", "12 ±0.1", "(3x)"),
    ("4x 5.2", "5.2", "(4x)"),
    ("2×R2", "R2", "(2x)"),
])
def test_a_count_is_split_off_and_normalised(text, rest, count):
    assert split_count(text) == (rest, count)


@pytest.mark.parametrize("text", [
    "M8x1.25",          # thread pitch, not a count
    "8x1.25",
    "12 x 45",          # a size, with spaces and a number after
    "9.25 ±0.5",
    "18 MIN",
    "R2",
    "",
])
def test_text_without_a_count_is_left_alone(text):
    assert split_count(text) == (text, None)


# --- the nominal as printed: "18 MIN", "R6 (2x)" ------------------------------
# The export has a nominal column and nothing else for a limit word or a count,
# so (operator, 2026-12-03) both ride in the nominal cell, written as printed.
# The tolerance columns keep the client's own MIN/MAX convention.
from app.pipeline.scan_text import find_limit, printed_nominal


@pytest.mark.parametrize("text,limit", [
    ("18 MIN", "MIN"), ("18 min", "MIN"), ("18 Min.", "MIN"), ("Ø12 MAX", "MAX"),
    ("MIN 18", "MIN"), ("18", None), ("MINIMUM 3", None), ("ADMIN 5", None), ("", None),
])
def test_find_limit_reads_a_min_or_max_word(text, limit):
    assert find_limit(text) == limit


@pytest.mark.parametrize("char_type,nominal,limit,count,expected", [
    ("Distance", "18", "MIN", None, "18 MIN"),
    ("Distance", "18", "MAX", None, "18 MAX"),
    ("Radius", "6", None, "(2x)", "R6 (2x)"),
    ("Diameter", "5", None, "(4x)", "Ø5 (4x)"),
    ("Diameter", "12", "MIN", None, "Ø12 MIN"),
    ("Distance", "18", "MIN", "(2x)", "18 MIN (2x)"),
    ("Radius", "6", None, None, "6"),          # nothing to carry: stays a clean number
    ("Distance", "", "MIN", None, ""),         # no nominal, nothing to attach to
])
def test_printed_nominal_carries_the_limit_and_count_with_its_symbol(
        char_type, nominal, limit, count, expected):
    assert printed_nominal(char_type, nominal, limit, count) == expected
