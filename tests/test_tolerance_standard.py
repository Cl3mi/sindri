"""The export names the general-tolerance standard the title block cites and
never computes values from it (spec §2.1: 45 of 93 untoleranced reads carry a
different printed tolerance the read lost)."""
from app.models import TitleField
from app.pipeline.tolerance_standard import find_standard


def _f(label="", value=""):
    return TitleField(label=label, value=value)


def test_finds_iso_2768_as_printed():
    fields = [_f("Scale", "1:1"), _f("Allgemeintoleranz", "DIN ISO 2768-mK")]
    assert find_standard(fields) == "DIN ISO 2768-mK"


def test_finds_other_standards_and_spacing_variants():
    assert find_standard([_f(value="ISO2768-f")]) == "ISO2768-f"
    assert find_standard([_f(value="DIN 7168 mittel")]) == "DIN 7168 mittel"
    assert find_standard([_f(value="ISO 22081")]) == "ISO 22081"


def test_a_standard_in_the_label_cell_is_found_too():
    assert find_standard([_f(label="Tolerierung ISO 2768-m", value="")]) == \
        "Tolerierung ISO 2768-m"


def test_no_standard_is_an_empty_string_never_a_guess():
    assert find_standard([_f("Material", "S235"), _f("Scale", "2:1")]) == ""
    assert find_standard([]) == ""


def test_module_is_light_enough_for_the_eval_package():
    """app.eval imports this; it must not pull in cv2/numpy."""
    import app.pipeline.tolerance_standard as m
    src = open(m.__file__, encoding="utf-8").read()
    assert "cv2" not in src and "numpy" not in src
