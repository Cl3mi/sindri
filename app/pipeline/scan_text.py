"""Adapting a manual scan's OCR text for parse_value (operator feedback
2026-12-03: a scanned Ø or GD&T symbol must set the characteristic).

parse_value is measured pipeline code and its classification of a symbol-led
value depends on a HINT the detector supplies; the scan tool has none. Rather
than change the parser, the scan endpoint normalises look-alike glyphs and picks
the existing GD&T path itself, so nothing the campaign measured moves."""
import re

from app.pipeline.parser import _GDT_SYMBOLS

# What readers emit for the signs parser.py knows: Paddle writes a printed Ø as
# U+2205 (empty set) or U+2300 (diameter sign), others as lowercase ø; U+27C2
# is perpendicularity, which the parser spells U+22A5.
_LOOK_ALIKES = str.maketrans({"ø": "Ø", "∅": "Ø", "⌀": "Ø", "⟂": "⊥"})


def normalize_scan_text(text: str) -> str:
    return text.translate(_LOOK_ALIKES)


def scan_hint(text: str) -> str:
    """'gdt' when the text carries a GD&T characteristic symbol, else ''. A
    degree sign wins: '∠45°' is an angle dimension (the parser's Angle), where
    '∠ 0.1 A' is an angularity frame."""
    if "°" in text:
        return ""
    return "gdt" if any(sym in text for sym in _GDT_SYMBOLS) else ""


# A count: "(2x)" at the end ("R6(2x)" has no space before the bracket), a bare
# "2x" after whitespace at the end, or "4x" / "(3x)" in front. [xX×] because
# readers emit all three. The digit after a leading x is refused so a thread
# pitch ("8x1.25") is never a count.
_X = r"[xX×]"
# Bracketed counts may be spaced ("( 2 X )"); bare ones must be tight ("2x"), so
# a spaced size such as "12 x 45" is not read as a count of 12.
_COUNT_SUFFIX = re.compile(rf"(?:\(\s*(\d{{1,2}})\s*{_X}\s*\)|(?<=\s)(\d{{1,2}}){_X})\s*$")
_COUNT_PREFIX = re.compile(
    rf"^\s*(?:\(\s*(\d{{1,2}})\s*{_X}\s*\)|(\d{{1,2}}){_X}(?!\d))\s*(?=\S)")


def split_count(text: str):
    """(text without its count, "(Nx)") or (text, None). The client's rule is that
    a count belongs to the dimension beside it; the export has no column for it,
    so the scan endpoint carries it in the nominal cell (operator, 2026-12-03).
    parse_value cannot be left to it: a leading count parses as the NOMINAL
    ('4x Ø5' came out Distance 4)."""
    m = _COUNT_SUFFIX.search(text)
    if m:
        return text[:m.start()].rstrip(), f"({m.group(1) or m.group(2)}x)"
    m = _COUNT_PREFIX.match(text)
    if m:
        return text[m.end():], f"({m.group(1) or m.group(2)}x)"
    return text, None


_LIMIT = re.compile(r"\b(MIN|MAX)\b\.?", re.IGNORECASE)
# The printed symbol of the types that have one: repeated in the nominal only
# when a limit word or a count has to be carried there.
_SYMBOL = {"Radius": "R", "Diameter": "Ø"}


def find_limit(text: str):
    """'MIN' / 'MAX' when the read carries that word, else None."""
    m = _LIMIT.search(text)
    return m.group(1).upper() if m else None


def printed_nominal(char_type: str, nominal: str, limit, count) -> str:
    """The nominal cell as printed. The export has no column for a MIN/MAX word
    or a count, so (operator, 2026-12-03) they ride in the nominal: "18 MIN",
    "R6 (2x)". With nothing to carry the nominal stays a clean number."""
    parts = [p for p in (limit, count) if p]
    if not parts or not nominal:
        return nominal
    return f"{_SYMBOL.get(char_type, '')}{nominal} {' '.join(parts)}"
