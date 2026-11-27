import re
from app.models import Characteristic
from app.pipeline import conventions as _conv

DIAMETER = "Diameter"
RADIUS = "Radius"
FLATNESS = "Flatness"
DISTANCE = "Distance"
MATERIAL = "Material"
NOTE = "Note"
THEORETICAL = "Theoretical"
REFERENCE = "Reference"

# GD&T characteristic symbols -> characteristic name. Tolerant of common
# OCR/VLM substitutions for the position symbol.
_GDT_SYMBOLS = {
    "⊕": "Position",
    "⏥": FLATNESS, "▱": FLATNESS,
    "○": "Circularity", "◯": "Circularity",
    "◎": "Concentricity",
    "⌭": "Cylindricity",
    "∥": "Parallelism",
    "⊥": "Perpendicularity",
    "∠": "Angularity",
    "⌖": "Position",
}


def _gdt_type(text: str) -> str:
    for sym, name in _GDT_SYMBOLS.items():
        if sym in text:
            return name
    # No symbol recognised. A leading diameter sign opens a CYLINDRICAL
    # tolerance zone, which flatness never has -- so the Flatness fallback is
    # the one answer that cannot be right. Position is the characteristic that
    # most often carries a Ø zone. The reader drops the symbol and keeps the Ø
    # on real frames (2026-09-25 gdt review, result doc §6-7).
    if text.lstrip().startswith(("Ø", "⌀")):
        return "Position"
    return FLATNESS    # default geometric tolerance when no symbol is recognized


# A signed decimal with EITHER separator, e.g. 0,1  -0.05  12  +0,1
_NUM = r"[+\-±]?\d+(?:[.,]\d+)?"
_NUM_RE = re.compile(_NUM)


def _norm(tok: str) -> str:
    """Normalize a captured number to European output: period decimal -> comma."""
    return tok.replace(".", ",")


def _clean(s: str) -> str:
    return s.replace("\n", " ").strip()


def _strip_sign(tok: str) -> str:
    return tok.lstrip("+")


def parse_value(raw: str, hint: str = "", conventions=None) -> Characteristic:
    """`conventions` names the value rules to run last on the plain-dimension
    path (app/pipeline/conventions.py); None means today's ACTIVE set. The eval
    harness passes BASELINE or a single rule to price each one alone."""
    text = _clean(raw)
    c = Characteristic(pos=0, raw_text=raw)

    # --- reference / Klammermaß: a NUMERIC value in parentheses, no tolerance.
    # A parenthetical text note (no number) falls through to normal handling. ---
    if text.startswith("(") and text.endswith(")"):
        nums = _NUM_RE.findall(text)
        if nums:
            c.char_type = REFERENCE
            c.nominal = _norm(_strip_sign(nums[0]))
            return c

    # --- non-numeric / text-class hints first ---
    if hint == "material":
        c.char_type = MATERIAL
        c.nominal = text
        return c
    if hint == "note":
        c.char_type = NOTE
        c.nominal = text
        return c
    if hint == "theoretical":
        nums = _NUM_RE.findall(text)
        c.char_type = THEORETICAL
        c.nominal = _norm(_strip_sign(nums[0])) if nums else ""
        return c

    if hint in ("gdt", "flatness"):
        # geometric tolerance: nominal is the controlled zero, the value is the
        # tolerance zone (spec example: Flatness -> 0 / 0,1 / 0).
        c.char_type = _gdt_type(text)
        nums = _NUM_RE.findall(text)        # ignores the leading Ø and datum letters
        c.nominal = "0"
        c.upper_tol = _norm(_strip_sign(nums[0])) if nums else ""
        c.lower_tol = "0"
        _conv.apply(c, text, _conv.ACTIVE if conventions is None else conventions,
                    path="gdt")
        return c

    # --- classify by leading symbol ---
    upper = text.upper()
    is_diameter = text.startswith("Ø") or bool(re.match(r"^[O0]\s*\d", text))
    is_radius = bool(re.match(r"^R\s*\d", upper))

    # strip the class prefix so number parsing is clean
    body = text
    if text.startswith("Ø"):
        body = text[1:]
    elif is_diameter:
        body = re.sub(r"^[O0]\s*", "", text, count=1)
    elif is_radius:
        body = re.sub(r"^R\s*", "", text, count=1, flags=re.IGNORECASE)

    if hint == "flatness":
        c.char_type = FLATNESS
    elif is_diameter:
        c.char_type = DIAMETER
    elif is_radius:
        c.char_type = RADIUS
    else:
        c.char_type = DISTANCE

    # --- symmetric tolerance: "5 ±0,1" / "5 ±0.1" ---
    sym = re.search(r"±\s*(\d+(?:[.,]\d+)?)", body)
    if sym:
        nominal_part = body[:sym.start()]
        nums = _NUM_RE.findall(nominal_part)
        c.nominal = _norm(nums[0]) if nums else ""
        c.upper_tol = _norm(sym.group(1))
        c.lower_tol = "-" + _norm(sym.group(1))
    else:
        nums = _NUM_RE.findall(body)
        signed = [n for n in nums if n[0] in "+-"]
        unsigned = [n for n in nums if n[0] not in "+-"]
        if unsigned:
            c.nominal = _norm(unsigned[0])
        elif nums:
            c.nominal = _norm(_strip_sign(nums[0]))
        if len(signed) >= 1:
            c.upper_tol = _norm(_strip_sign(signed[0]))
        if len(signed) >= 2:
            # The second tolerance keeps its OWN sign: "+0,2 +0,1" puts both
            # limits above the nominal. Prefixing "-" here once produced the
            # malformed "-+0,1" (2026-10-07 fix).
            c.lower_tol = (_norm(signed[1]) if signed[1][0] == "-"
                           else _norm(_strip_sign(signed[1])))
        # a single explicit upper tol followed by an unsigned 0 is a MAX-type
        # zero lower tol (e.g. "Ø6.6 +0.2 0")
        if (len(signed) == 1 and signed[0][0] == "+"
                and len(unsigned) >= 2 and _norm(unsigned[1]) in ("0", "0,0")):
            c.lower_tol = "0"

    # --- flatness convention: nominal is the controlled feature (0), tol is the value ---
    if c.char_type == FLATNESS and c.upper_tol == "" and c.nominal:
        c.upper_tol = c.nominal
        c.nominal = "0"

    # --- the client's column conventions (conventions.py) ---
    _conv.apply(c, body, _conv.ACTIVE if conventions is None else conventions)
    return c
