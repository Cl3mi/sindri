"""One definition of how a balloon looks (feedback round 1, F2): thicker
strokes than before, a deployment setting, and the whole balloon scaled by the
square root of the sheet's short side so it stays proportional across formats.
Spec: docs/superpowers/specs/2026-11-27-balloon-style-design.md."""
import math

import pytest

from app.pipeline import balloon_style as bs

A4, A3, A1 = 595.28, 841.89, 1683.78   # ISO 216 short sides in PDF points


def test_baseline_is_the_style_before_this_change():
    """FROZEN: what every balloon before F2 was drawn and placed with."""
    assert bs.BASELINE_STYLE == bs.BalloonStyle(9.0, 1.5, 1.0, 10.0)


def test_defaults_at_the_reference_format():
    s = bs.style_for_page(A3)
    assert (s.radius_pt, s.circle_pt, s.leader_pt, s.font_pt) == (
        9.0, 1.75, 1.25, 10.0)


def test_square_root_scaling_and_clamp():
    assert bs.scale_factor(A3) == pytest.approx(1.0)
    assert bs.scale_factor(A1) == pytest.approx(math.sqrt(A1 / A3))
    assert bs.scale_factor(A4) == pytest.approx(math.sqrt(A4 / A3))
    assert bs.scale_factor(10 * A1) == 2.0
    assert bs.scale_factor(A3 / 10) == 0.75


def test_every_value_scales_together():
    s, f = bs.style_for_page(A1), bs.scale_factor(A1)
    assert (s.radius_pt, s.circle_pt, s.leader_pt, s.font_pt) == pytest.approx(
        (9.0 * f, 1.75 * f, 1.25 * f, 10.0 * f))


@pytest.mark.parametrize("size", [None, float("nan"), float("inf"), 0, -5])
def test_unknown_or_unreal_page_size_means_factor_one(size):
    assert bs.scale_factor(size) == 1.0


def test_blank_settings_fall_back_and_case_and_padding_are_forgiven(monkeypatch):
    for name in ("SINDRI_BALLOON_RADIUS_PT", "SINDRI_BALLOON_REF_FORMAT",
                 "SINDRI_BALLOON_SCALING"):
        monkeypatch.setenv(name, "  ")
    assert bs.settings().style.radius_pt == 9.0
    assert bs.settings().ref_format == "A3" and bs.settings().scaling == "sqrt"
    monkeypatch.setenv("SINDRI_BALLOON_REF_FORMAT", " a3 ")
    assert bs.settings().ref_format == "A3"
    for v in ("off", "OFF"):
        monkeypatch.setenv("SINDRI_BALLOON_SCALING", v)
        assert bs.scale_factor(A1) == 1.0


def test_settings_are_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_RADIUS_PT", "10")
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "2")
    monkeypatch.setenv("SINDRI_BALLOON_LEADER_PT", "1.5")
    monkeypatch.setenv("SINDRI_BALLOON_FONT_PT", "11")
    monkeypatch.setenv("SINDRI_BALLOON_REF_FORMAT", "A4")
    s = bs.style_for_page(A4)
    assert (s.radius_pt, s.circle_pt, s.leader_pt, s.font_pt) == (10, 2, 1.5, 11)


def test_scaling_off_gives_factor_one_everywhere(monkeypatch):
    monkeypatch.setenv("SINDRI_BALLOON_SCALING", "off")
    assert bs.scale_factor(A1) == 1.0


_POS = " must be a positive number"
@pytest.mark.parametrize("name,value,message", [
    ("SINDRI_BALLOON_RADIUS_PT", "abc", "SINDRI_BALLOON_RADIUS_PT" + _POS),
    ("SINDRI_BALLOON_CIRCLE_PT", "0", "SINDRI_BALLOON_CIRCLE_PT" + _POS),
    ("SINDRI_BALLOON_LEADER_PT", "-1", "SINDRI_BALLOON_LEADER_PT" + _POS),
    ("SINDRI_BALLOON_FONT_PT", "nan", "SINDRI_BALLOON_FONT_PT" + _POS),
    ("SINDRI_BALLOON_REF_FORMAT", "B5",
     "SINDRI_BALLOON_REF_FORMAT must be one of A4, A3, A2, A1, A0"),
    ("SINDRI_BALLOON_SCALING", "linear",
     "SINDRI_BALLOON_SCALING must be sqrt or off")])
def test_an_invalid_setting_is_refused_by_name_never_by_value(
        monkeypatch, name, value, message):
    monkeypatch.setenv(name, value)
    with pytest.raises(bs.BalloonStyleError) as e:
        bs.settings()
    assert str(e.value) == message


def test_module_stays_stdlib_only():
    """place.py is pure geometry and app.eval may import it; no fitz/cv2."""
    src = open(bs.__file__, encoding="utf-8").read()
    assert "fitz" not in src and "cv2" not in src and "numpy" not in src


def test_runtime_refuses_to_boot_on_an_invalid_balloon_setting(monkeypatch):
    """A typo in a deployment setting must fail loudly at boot, not ship odd
    balloons on the first export (same rule as SINDRI_RETENTION_DAYS)."""
    from app.batch.runtime import Runtime
    monkeypatch.setenv("SINDRI_BALLOON_CIRCLE_PT", "thick")
    with pytest.raises(bs.BalloonStyleError):
        Runtime.from_env(lambda *a, **k: None, lambda *a, **k: None)
