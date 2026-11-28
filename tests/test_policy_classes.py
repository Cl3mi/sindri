"""The never/always-balloon classes the client named in feedback round 1
(docs/superpowers/specs/2026-11-28-ballooning-policy-design.md). Each
predicate errs toward NOT matching: a firing drops a balloon, a miss only
leaves the balloon the client already deletes by hand."""
import pytest

from app.pipeline import policy_classes as pc


@pytest.mark.parametrize("raw", ["(12,5)", "( 40,2 )", "(12)", "(1,5x45°)"])
def test_bracketed_reads_are_reference_dimensions(raw):
    assert pc.is_bracketed(raw)


@pytest.mark.parametrize("raw", ["R5 (2x)", "12,5", "(A)", "(SIEHE NOTE)",
                                 "(1) (2)", ""])
def test_a_dimension_that_merely_carries_parentheses_is_not_bracketed(raw):
    # "R5 (2x)" is a real radius with a count; "(A)" holds no number; "(1) (2)"
    # is two groups, not one reference value.
    assert not pc.is_bracketed(raw)


@pytest.mark.parametrize("raw", ["4x", "2 x", "4X", "3×", "x4", " 12x "])
def test_a_bare_count_is_a_multiplier(raw):
    assert pc.is_count_multiplier(raw)


@pytest.mark.parametrize("raw", ["4x R2,5", "4", "4x45°", "M4x0,7", "1234x", ""])
def test_a_dimension_carrying_a_count_is_not_a_multiplier(raw):
    # "4x R2,5" is the radius the count belongs to: it is the balloon to KEEP.
    assert not pc.is_count_multiplier(raw)


@pytest.mark.parametrize("raw", ["B", "c", "(B)", "△C", "A-A", "B – B", "Ä"])
def test_letters_and_section_labels_are_single_letter_marks(raw):
    assert pc.is_single_letter(raw)


@pytest.mark.parametrize("raw", ["A1", "M6", "R1", "AB", "A-B", "0,1 A", ""])
def test_anything_with_a_digit_or_two_different_letters_is_not(raw):
    # M6 is a thread and R1 a radius; "0,1 A" is a GD&T value with a datum.
    assert not pc.is_single_letter(raw)


@pytest.mark.parametrize("raw", ["201, 202, 203, 204", "201; 202", "5 6 7",
                                 "201,  202"])
def test_lists_of_integers_are_note_number_lists(raw):
    assert pc.is_number_list(raw)


@pytest.mark.parametrize("raw", ["10,2", "201", "0,125", "201,202", "1, 2 mm",
                                 "Note 1, 2", ""])
def test_a_decimal_or_a_single_number_is_not_a_list(raw):
    # "201,202" without a space reads as a decimal: refuse rather than guess.
    assert not pc.is_number_list(raw)


@pytest.mark.parametrize("raw", ["1.4301", "S235JR", "DC01", "EN AW-6082",
                                 "AlMg3", "X5CrNi18-10", "verzinkt",
                                 "pulverbeschichtet RAL 9005", "eloxiert",
                                 "Gewicht: 0,45 kg", "120 g", "Werkstoff"])
def test_material_coating_and_weight_are_material_core(raw):
    assert pc.is_material_core(raw)


@pytest.mark.parametrize("raw", ["B", "3", "20 ±0,1", "Ra 1,6", "", "ISO 2768-mK",
                                 "M8-6g", "Masse ohne Toleranz"])
def test_other_material_table_cells_are_not(raw):
    assert not pc.is_material_core(raw)


@pytest.mark.parametrize("raw,expected", [
    ("verzinkt", True), ("RAL 9005", True), ("2,5 kg", True),
    ("Gewicht", True), ("S235JR", False), ("1.4301", False), ("", False)])
def test_coating_or_weight_is_told_apart_from_a_material_designation(raw, expected):
    # Gold scores only Material, so a returned coating or weight row prices as
    # a false detection; class_check reports those apart from real materials.
    assert pc.is_coating_or_weight(raw) is expected
