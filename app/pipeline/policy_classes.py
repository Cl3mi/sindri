"""Text classes the client never (or always) balloons -- feedback round 1,
sub-project B1 (docs/superpowers/specs/2026-11-28-ballooning-policy-design.md).

Pure predicates over a raw read, with no Characteristic and no pipeline
import, so the policy rules and the eval diagnostic call the SAME functions.
Each errs toward NOT matching: a predicate that fires sends a balloon to the
tray, while a class it misses only leaves the balloon the client already
deletes by hand today."""
import re

_DIGIT = re.compile(r"\d")
_COUNT = re.compile(r"^(?:\d{1,3}\s*[xX×]|[xX×]\s*\d{1,3})$")
_LETTER = r"[A-Za-zÄÖÜäöü]"
# One letter (a revision index, a view name), or a section label "A-A".
_SINGLE = re.compile(rf"^(?:{_LETTER}|({_LETTER})\s*[-–]\s*\1)$")
# Surrounding marks a revision index is drawn in: parentheses, a triangle.
_DECOR = "()[]△▲▽∆ \t"
# Items separated by ";", by whitespace, or by a comma FOLLOWED by
# whitespace -- "201,202" is a decimal as far as anyone can tell.
_LIST = re.compile(r"^\d{1,4}(?:(?:\s*;\s*|,\s+|\s+)\d{1,4})+$")

# Material designations: Werkstoff numbers, EN steel / aluminium / copper
# names, common plastics. Checked only on rows the detector already called
# `material`, so a stray match costs a review flag, never a drop.
_MATERIAL = re.compile(
    r"\b(?:1\.\d{4}|S\d{3}[A-Z0-9]*|DC0\d|DX5\d[A-Z]*|C\d{2}E?|"
    r"X\d+[A-Z][A-Za-z0-9-]*|EN\s?AW|Al(?:Mg|Si|Zn|Cu)\w*|CuZn\w*|"
    r"PA\s?\d+|POM|PTFE|PE-?HD|Werkstoff|Material)\b", re.IGNORECASE)
_COATING = re.compile(
    r"verzink|beschicht|eloxi|lackier|pulver|galvani|chromat|vernickel|"
    r"brüniert|RAL\s?\d{4}|coating|anodi[sz]|powder", re.IGNORECASE)
# The number must not sit glued to a preceding token ("M8-6g" is a thread
# tolerance class). "Masse" is left out: in Swiss German it means dimensions.
_WEIGHT = re.compile(r"(?<![\w-])\d+(?:[.,]\d+)?\s?(?:kg|g)\b|\bGewicht\b|\bweight\b",
                     re.IGNORECASE)


def is_bracketed(raw: str) -> bool:
    """A reference (Klammermaß) read: ONE parenthesised group holding a
    number is the whole read. "R5 (2x)" is a real radius with a count."""
    t = (raw or "").strip()
    return (t.startswith("(") and t.endswith(")")
            and t.count("(") == 1 and t.count(")") == 1
            and bool(_DIGIT.search(t)))


def is_count_multiplier(raw: str) -> bool:
    """A bare count ("4x") detected on its own. It belongs to the dimension
    beside it; "4x R2,5" read whole IS that dimension and must not match."""
    return bool(_COUNT.match((raw or "").strip()))


def is_single_letter(raw: str) -> bool:
    """A revision index or a view label: one letter, or "A-A", optionally
    drawn in parentheses or a triangle. Any digit disqualifies (M6, R1)."""
    t = (raw or "").strip(_DECOR)
    return bool(t) and not _DIGIT.search(t) and bool(_SINGLE.match(t))


def is_number_list(raw: str) -> bool:
    """Two or more integers and nothing else: boxed note references
    ("201, 202, 203") that point at the notes block."""
    return bool(_LIST.match((raw or "").strip()))


def is_material_core(raw: str) -> bool:
    """Material, coating or weight -- what the client balloons from a
    material table or title block "99% of the time"; nothing else there."""
    t = raw or ""
    return bool(_MATERIAL.search(t) or _COATING.search(t) or _WEIGHT.search(t))


def is_coating_or_weight(raw: str) -> bool:
    """The coating and weight halves of `is_material_core`. Gold scores only
    Material, so a coating or weight row can never pair; the eval reports
    those apart from real material designations."""
    t = raw or ""
    return bool(_COATING.search(t) or _WEIGHT.search(t))
