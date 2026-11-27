"""How a balloon looks: the one definition the PDF renderer and the placement
code share, so a balloon is never drawn bigger than the space placement kept
free for it.

Feedback round 1 (F2): the client wanted a slightly thicker circle and leader,
ideally a setting, and the size proportional on every sheet format. Values are
set at the REFERENCE format and scaled by sqrt(short side / reference short
side), clamped to [0.75, 2]: drawing lettering grows roughly sqrt(2) per two
ISO format steps (ISO 3098), not in proportion to the sheet. Design:
docs/superpowers/specs/2026-11-27-balloon-style-design.md.

Stdlib only: place.py is pure geometry, and importing PyMuPDF here would drag
it into every placement caller."""
import math
import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class BalloonStyle:
    radius_pt: float
    circle_pt: float
    leader_pt: float
    font_pt: float


# FROZEN: what every balloon before F2 was drawn and placed with (9 pt radius,
# 1.5 / 1.0 strokes, 10 pt number, no scaling). Recording compares against
# this, as active_crop_knobs compares against _BASELINE_CROP_KNOBS.
BASELINE_STYLE = BalloonStyle(9.0, 1.5, 1.0, 10.0)

_DEFAULTS = {"SINDRI_BALLOON_RADIUS_PT": 9.0, "SINDRI_BALLOON_CIRCLE_PT": 1.75,
             "SINDRI_BALLOON_LEADER_PT": 1.25, "SINDRI_BALLOON_FONT_PT": 10.0}
# ISO 216 short sides in PDF points (mm * 72 / 25.4).
_FORMATS = {"A4": 595.28, "A3": 841.89, "A2": 1190.55, "A1": 1683.78,
            "A0": 2383.94}
# Provisional until the operator confirms the format of the drawings the
# client called "the right size" (spec §2.4).
_DEFAULT_FORMAT = "A3"
_CLAMP = (0.75, 2.0)


class BalloonStyleError(ValueError):
    """A fixed sentence naming the variable, never its value: the message is
    printed where an agent reads it."""


@dataclass(frozen=True)
class Settings:
    style: BalloonStyle          # at the reference format
    ref_format: str
    scaling: str                 # "sqrt" or "off"


def settings() -> Settings:
    """The deployment settings, validated. Read on every call (cheap), so a
    test's monkeypatched environment applies without any cache to reset."""
    values = {}
    for name, default in _DEFAULTS.items():
        # Blank or whitespace-only counts as unset, like an empty string.
        raw = (os.environ.get(name) or "").strip()
        try:
            v = float(raw) if raw else default
        except ValueError:
            raise BalloonStyleError(f"{name} must be a positive number") from None
        if not math.isfinite(v) or v <= 0:
            raise BalloonStyleError(f"{name} must be a positive number")
        values[name] = v
    ref = (os.environ.get("SINDRI_BALLOON_REF_FORMAT", "").strip()
           or _DEFAULT_FORMAT).upper()
    if ref not in _FORMATS:
        raise BalloonStyleError(
            "SINDRI_BALLOON_REF_FORMAT must be one of A4, A3, A2, A1, A0")
    scaling = (os.environ.get("SINDRI_BALLOON_SCALING", "").strip()
               or "sqrt").lower()
    if scaling not in ("sqrt", "off"):
        raise BalloonStyleError("SINDRI_BALLOON_SCALING must be sqrt or off")
    return Settings(BalloonStyle(values["SINDRI_BALLOON_RADIUS_PT"],
                                 values["SINDRI_BALLOON_CIRCLE_PT"],
                                 values["SINDRI_BALLOON_LEADER_PT"],
                                 values["SINDRI_BALLOON_FONT_PT"]),
                    ref, scaling)


def scale_factor(short_side_pt: Optional[float]) -> float:
    """sqrt(short side / reference short side), clamped; 1.0 when the page
    size is unknown or scaling is off, i.e. exactly the reference style."""
    s = settings()
    # NaN fails every comparison, so it must be refused by isfinite, not <= 0
    # (it used to come back as a NaN factor and a NaN radius).
    if (short_side_pt is None or not math.isfinite(short_side_pt)
            or short_side_pt <= 0 or s.scaling == "off"):
        return 1.0
    f = math.sqrt(short_side_pt / _FORMATS[s.ref_format])
    return min(max(f, _CLAMP[0]), _CLAMP[1])


def style_for_page(short_side_pt: Optional[float]) -> BalloonStyle:
    base, f = settings().style, scale_factor(short_side_pt)
    return BalloonStyle(base.radius_pt * f, base.circle_pt * f,
                        base.leader_pt * f, base.font_pt * f)


def recorded() -> Optional[dict]:
    """The style for RunConfig.extra / the review header; None when it is
    exactly BASELINE_STYLE with scaling off, i.e. what every older dump used."""
    s = settings()
    if s.style == BASELINE_STYLE and s.scaling == "off":
        return None
    return {"radius_pt": s.style.radius_pt, "circle_pt": s.style.circle_pt,
            "leader_pt": s.style.leader_pt, "font_pt": s.style.font_pt,
            "ref_format": s.ref_format, "scaling": s.scaling}
