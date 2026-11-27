"""The client's conventions for the nominal / O-TOL / U-TOL columns.

The client builds a report macro on our Excel export, so each column must mean
exactly what their report expects (feedback round 1, 2026-11-26; design in
docs/superpowers/specs/2026-11-27-value-conventions-design.md). Every rule is
NAMED so `score --reparse-check` can price it alone and `RunConfig.extra`
can record which ones produced a dump.

Rules read the TOKENS of `body` (the read with its Ø/R prefix stripped), not
the fields parse_value already filled: the parser has already put a lone
negative tolerance into upper_tol by then, which is the very bug the client
reported. Each rule is `fn(c, body) -> None` and mutates `c`.

Stdlib + models only, and never imports parser: parser imports this."""
import re
from typing import Callable, Dict, List, Sequence, Tuple

from app.models import Characteristic

# Same pattern as parser._NUM_RE (test_number_pattern_matches_the_parsers).
_NUM_RE = re.compile(r"[+\-±]?\d+(?:[.,]\d+)?")

Rule = Callable[[Characteristic, str], None]

# Closed char_type names the rules emit; the scorer, the review UI and their
# drift tests import these instead of repeating the strings.
ANGLE = "Angle"
SURFACE_PROFILE = "Surface profile"


def _norm(tok: str) -> str:
    """Period decimal -> comma, as parser._norm."""
    return tok.replace(".", ",")


def _radius_max(c: Characteristic, body: str) -> None:
    # Today's parser.py rule, moved unchanged: a radius printed "MAX" with no
    # tolerance has upper tol 0. BASELINE only; max_limit generalises it.
    if c.char_type == "Radius" and c.upper_tol == "" and "MAX" in body.upper():
        c.upper_tol = "0"


def _split(body: str) -> Tuple[List[str], List[str]]:
    """Signed ("+x"/"-x") and unsigned numeric tokens. A "±x" token counts as
    unsigned here; the rules below never fire on a symmetric read anyway."""
    nums = _NUM_RE.findall(body)
    signed = [n for n in nums if n[0] in "+-"]
    unsigned = [n for n in nums if n[0] not in "+-"]
    return signed, unsigned


def _place_one(c: Characteristic, tok: str) -> None:
    """One printed tolerance: it goes to the column its sign names and the
    other column is 0 (client rule 1)."""
    t = _norm(tok)
    if t.startswith("-"):
        c.upper_tol, c.lower_tol = "0", t
    else:
        c.upper_tol, c.lower_tol = t.lstrip("+"), "0"


def _single_tolerance(c: Characteristic, body: str) -> None:
    # Fires only WITH a printed nominal; the nominal-less shape is edge_break,
    # so the two can never both fire.
    signed, unsigned = _split(body)
    if "±" in body or len(signed) != 1 or not unsigned:
        return
    _place_one(c, signed[0])


def _edge_break(c: Characteristic, body: str) -> None:
    # An ISO 13715 edge callout prints only signed limits ("-0,3"); the
    # client's report wants nominal 0 with the limits in their columns.
    signed, unsigned = _split(body)
    if "±" in body or not signed or unsigned:
        return
    c.nominal = "0"
    if len(signed) == 1:
        _place_one(c, signed[0])
        return
    a, b = (_norm(t) for t in signed[:2])
    if a.startswith("-") and b.startswith("+"):
        a, b = b, a
    c.upper_tol = a.lstrip("+")
    c.lower_tol = b if b.startswith("-") else b.lstrip("+")


_MIN_RE = re.compile(r"(?<![A-Za-z])MIN(?![A-Za-z])", re.IGNORECASE)
_MAX_RE = re.compile(r"(?<![A-Za-z])MAX(?![A-Za-z])", re.IGNORECASE)


def _min_limit(c: Characteristic, body: str) -> None:
    # A MIN dimension is bounded below by its nominal and open above: U-TOL 0,
    # O-TOL empty (client rule 2, "leave the upper empty").
    if not c.upper_tol and not c.lower_tol and _MIN_RE.search(body):
        c.lower_tol = "0"


def _max_limit(c: Characteristic, body: str) -> None:
    # The mirror of MIN, for every characteristic type (radius_max did radii
    # only). The client stated MIN; MAX is the same convention reflected.
    if not c.upper_tol and not c.lower_tol and _MAX_RE.search(body):
        c.upper_tol = "0"


def is_limit_fill(c: Characteristic) -> bool:
    """Whether `c`'s tolerance columns are exactly what min_limit / max_limit
    write for its read. Lives here, beside the rules, so the flag that keeps
    those rows in review (policy_rules.limit_filled) cannot drift from them."""
    text = c.raw_text or ""
    return ((c.upper_tol == "" and c.lower_tol == "0"
             and bool(_MIN_RE.search(text)))
            or (c.upper_tol == "0" and c.lower_tol == ""
                and bool(_MAX_RE.search(text))))


# A number and a degree value joined by x, either order: a chamfer ("0,5x45°").
_CHAMFER_RE = re.compile(r"\d\s*[x×X]\s*\d+(?:[.,]\d+)?\s*°|°\s*[x×X]\s*\d")


def _angle_type(c: Characteristic, body: str) -> None:
    # The parser has no angle class, so "30° ±3°" was a Distance. The client's
    # report has an "Angle" type; the number regex already skips the "°".
    # A chamfer is skipped: its nominal is the leg length, and typing it Angle
    # would label a length as an angle. Only the TYPE is protected: for the
    # reversed "45°x0,5" the parser's nominal is already the 45 (the first
    # unsigned number) before any convention runs -- a pre-existing nominal
    # gap this rule does not touch; it only avoids labelling it Angle.
    if _CHAMFER_RE.search(body):
        return
    if "°" in body and c.char_type == "Distance":
        c.char_type = ANGLE


def _surface_profile(c: Characteristic, text: str) -> None:
    # Client feedback round 1 names Surface profile as its own type. A rule and
    # not a _GDT_SYMBOLS entry so BASELINE still reproduces the old parser, which
    # typed the frame Flatness by default. Order: this runs after _gdt_type and
    # overrides any symbol it already recognised (a stacked "⊕ … ⌓" becomes
    # Surface profile). Rare; the per-rule pricing in reparse-check counts it.
    if "⌓" in text:
        c.char_type = SURFACE_PROFILE


RULES: Tuple[Tuple[str, Rule], ...] = (
    ("angle_type", _angle_type),
    ("edge_break", _edge_break),
    ("single_tolerance", _single_tolerance),
    ("min_limit", _min_limit),
    ("max_limit", _max_limit),
    ("radius_max", _radius_max),
)
# GD&T-path rules, a separate ordered tuple: a GD&T rule must never run on a
# plain dimension and a dimension rule never on a GD&T frame.
GDT_RULES: Tuple[Tuple[str, Rule], ...] = (
    ("surface_profile", _surface_profile),
)
_ALL_NAMES = {n for n, _ in RULES} | {n for n, _ in GDT_RULES}

# FROZEN: what parse_value did before this module existed. Never edit it; a
# dump without RunConfig.extra["conventions"] was produced by exactly this.
BASELINE: Tuple[str, ...] = ("radius_max",)
ACTIVE: Tuple[str, ...] = ("angle_type", "edge_break", "single_tolerance",
                           "min_limit", "max_limit", "surface_profile")


def apply(c: Characteristic, body: str, names: Sequence[str],
          path: str = "dimension") -> None:
    """Run the named rules of `path` ("dimension" or "gdt") in tuple order (the
    order is the contract, not the order of `names`). Names are validated
    against both paths together, so a typo is refused whichever path runs."""
    names = tuple(names)  # a generator would be spent by the check below
    unknown = sorted(set(names) - _ALL_NAMES)
    if unknown:
        raise ValueError(f"unknown convention rule(s): {unknown}")
    if path not in ("dimension", "gdt"):
        raise ValueError(f"unknown convention path: {path!r}")
    for name, fn in (RULES if path == "dimension" else GDT_RULES):
        if name in names:
            fn(c, body)
