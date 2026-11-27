from app.pipeline.parser import parse_value, DIAMETER, RADIUS, FLATNESS, DISTANCE, MATERIAL, THEORETICAL, REFERENCE

def test_distance_stacked_tolerance():
    c = parse_value("1,2 +0,1 -0,1")
    assert c.char_type == DISTANCE
    assert c.nominal == "1,2"
    assert c.upper_tol == "0,1"
    assert c.lower_tol == "-0,1"

def test_distance_multiline():
    c = parse_value("3,2\n+0,05\n-0,05")
    assert c.char_type == DISTANCE
    assert c.nominal == "3,2"
    assert c.upper_tol == "0,05"
    assert c.lower_tol == "-0,05"

def test_diameter_symbol():
    c = parse_value("Ø7 +0,1 -0,1")
    assert c.char_type == DIAMETER
    assert c.nominal == "7"
    assert c.upper_tol == "0,1"
    assert c.lower_tol == "-0,1"

def test_diameter_misread_O_prefix():
    c = parse_value("O12 +0,05 -0,05")
    assert c.char_type == DIAMETER
    assert c.nominal == "12"

def test_radius_max():
    c = parse_value("R0,5 MAX")
    assert c.char_type == RADIUS
    assert c.nominal == "0,5"
    assert c.upper_tol == "0"
    assert c.lower_tol == ""

def test_flatness_symbol():
    c = parse_value("0,1", hint="flatness")
    assert c.char_type == FLATNESS
    assert c.nominal == "0"
    assert c.upper_tol == "0,1"

def test_symmetric_tolerance():
    c = parse_value("5 ±0,1")
    assert c.nominal == "5"
    assert c.upper_tol == "0,1"
    assert c.lower_tol == "-0,1"

def test_material_text():
    c = parse_value("Cu-ETP_R240", hint="material")
    assert c.char_type == MATERIAL
    assert c.nominal == "Cu-ETP_R240"
    assert c.upper_tol == "" and c.lower_tol == ""

def test_plain_distance_no_tol():
    c = parse_value("7,2")
    assert c.char_type == DISTANCE
    assert c.nominal == "7,2"
    assert c.upper_tol == "" and c.lower_tol == ""

def test_period_decimal_diameter_stacked():
    c = parse_value("Ø6.6 +0.2 0")
    assert c.char_type == DIAMETER
    assert c.nominal == "6,6"
    assert c.upper_tol == "0,2"
    assert c.lower_tol == "0"

def test_period_decimal_distance_symmetric_pair():
    c = parse_value("15 +0.05 -0.05")
    assert c.nominal == "15"
    assert c.upper_tol == "0,05"
    assert c.lower_tol == "-0,05"

def test_period_decimal_symmetric_pm():
    c = parse_value("5 ±0.1")
    assert c.nominal == "5"
    assert c.upper_tol == "0,1"
    assert c.lower_tol == "-0,1"

def test_period_decimal_max_zero_lower_tol():
    c = parse_value("Ø6.6 +0.2 0.0")
    assert c.upper_tol == "0,2"
    assert c.lower_tol == "0"

def test_negative_single_tol_does_not_trigger_max_zero():
    c = parse_value("10 -0.5 0")
    # the single signed token is negative -> MAX-zero rule must NOT fire
    assert c.lower_tol != "0"


def test_theoretical_boxed_value_nominal_only():
    c = parse_value("20", hint="theoretical")
    assert c.char_type == THEORETICAL
    assert c.nominal == "20"
    assert c.upper_tol == "" and c.lower_tol == ""

def test_theoretical_period_decimal():
    c = parse_value("12.5", hint="theoretical")
    assert c.char_type == THEORETICAL
    assert c.nominal == "12,5"
    assert c.upper_tol == "" and c.lower_tol == ""

def test_reference_parenthesized_nominal_only():
    c = parse_value("(1)")
    assert c.char_type == REFERENCE
    assert c.nominal == "1"
    assert c.upper_tol == "" and c.lower_tol == ""

def test_reference_parenthesized_multi_digit():
    c = parse_value("(20)")
    assert c.char_type == REFERENCE
    assert c.nominal == "20"

def test_parenthetical_text_note_is_not_reference():
    c = parse_value("(optional)")
    assert c.char_type != REFERENCE


def test_gdt_position_frame():
    c = parse_value("⊕ Ø0.1 A", hint="gdt")
    assert c.char_type == "Position"
    assert c.nominal == "0"
    assert c.upper_tol == "0,1"
    assert c.lower_tol == "0"

def test_gdt_flatness_value_only_defaults_to_flatness():
    c = parse_value("0.1", hint="gdt")
    assert c.char_type == FLATNESS
    assert c.nominal == "0"
    assert c.upper_tol == "0,1"
    assert c.lower_tol == "0"

def test_flatness_hint_still_works_as_gdt_alias():
    c = parse_value("0,1", hint="flatness")
    assert c.char_type == FLATNESS
    assert c.nominal == "0"
    assert c.upper_tol == "0,1"

def test_gdt_hint_on_plain_tolerance_text_is_not_position():
    # a normal tolerance string routed through the gdt hint must NOT match the
    # '+' sign as a position symbol; with no real symbol it defaults to Flatness
    c = parse_value("1,2 +0,1 -0,1", hint="gdt")
    assert c.char_type != "Position"


# --- a cylindrical zone is never flatness -------------------------------------
#
# _gdt_type falls back to Flatness when it recognises no symbol. The gdt review
# (2026-09-25, docs/plans/2026-09-25-gdt-review-result.md §6-7) found the
# reader drops the characteristic symbol on most gdt frames, and on several
# keeps only the diameter sign that opens a CYLINDRICAL tolerance zone. Flatness
# never has one, so for such a frame the fallback was the one answer that could
# not be right. Position is the characteristic that most often carries a Ø zone.

def test_a_leading_diameter_zone_with_no_symbol_defaults_to_position():
    for text in ("Ø0,4 A", "⌀0,4 A", " Ø 0.4 A B"):
        c = parse_value(text, hint="gdt")
        assert c.char_type == "Position", text
        assert (c.nominal, c.upper_tol, c.lower_tol) == ("0", "0,4", "0"), text


def test_a_recognised_symbol_still_wins_over_the_zone_default():
    """A Ø zone also appears on orientation frames; when the symbol survived,
    it decides."""
    assert parse_value("∥ Ø0,1 A", hint="gdt").char_type == "Parallelism"
    assert parse_value("⊥ Ø0,1 A", hint="gdt").char_type == "Perpendicularity"


def test_without_a_zone_the_flatness_default_is_unchanged():
    assert parse_value("0,1 A", hint="gdt").char_type == FLATNESS
    assert parse_value("A Ø0,1", hint="gdt").char_type == FLATNESS


# --- a positive second tolerance (docs/plans/2026-10-07-parser-plus-lower-registration.md)

def test_two_positive_tolerances_keep_the_lower_ones_sign():
    """'20 +0,2 +0,1' puts BOTH limits above the nominal (20,1 to 20,2). The
    second tolerance carries its own '+'; prefixing '-' produced the malformed
    '-+0,1', a value no gold row can ever equal."""
    from app.pipeline.parser import parse_value
    c = parse_value("20 +0,2 +0,1")
    assert (c.nominal, c.upper_tol, c.lower_tol) == ("20", "0,2", "0,1")


def test_the_usual_signed_shapes_are_unchanged():
    from app.pipeline.parser import parse_value
    for text, expected in [("20 +0,2 -0,1", ("20", "0,2", "-0,1")),
                           ("20 -0,1 -0,2", ("20", "-0,1", "-0,2")),
                           ("Ø6,6 +0,2 0", ("6,6", "0,2", "0")),
                           ("20 ±0,1", ("20", "0,1", "-0,1"))]:
        c = parse_value(text)
        assert (c.nominal, c.upper_tol, c.lower_tol) == expected, text


def test_a_positive_lower_tolerance_now_renders_as_a_training_target():
    """targets._verified refused this shape because the parser could not read
    it back; with the fix it round-trips (CLAUDE.md: a parser edit moves the
    training-target path too)."""
    from app.eval.models import GoldCharacteristic
    from app.train.targets import render_target
    gold = GoldCharacteristic(balloon=1, char_type="Distance", nominal="20",
                              upper_tol="0,2", lower_tol="0,1")
    assert render_target(gold) == "20 +0,2 +0,1"


def test_surface_profile_symbol_is_recognised():
    """Client feedback round 1 names Surface profile as its own type; without
    the symbol the frame fell back to Flatness."""
    c = parse_value("⌓ 2 A B", hint="gdt")
    assert c.char_type == "Surface profile"
    assert (c.nominal, c.upper_tol, c.lower_tol) == ("0", "2", "0")
