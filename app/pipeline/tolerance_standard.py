"""Which general-tolerance standard a drawing's title block cites.

The client's convention is that untoleranced dimensions take the general
tolerance; the export NAMES the standard and never computes values from it
(docs/superpowers/specs/2026-11-27-value-conventions-design.md §2.1). Not to
be confused with the killed ISO-2768 fill experiment under app/eval, which the
pipeline must never import (a test greps this package for its module name, so
do not spell it out here).

Stdlib only: app/eval/reparse.py counts coverage with it."""
import re
from typing import Iterable

from app.models import TitleField

_STANDARD_RE = re.compile(r"(ISO\s*2768|DIN\s*7168|ISO\s*22081)", re.IGNORECASE)


def find_standard(fields: Iterable[TitleField]) -> str:
    """The first title-block cell (value, then label) naming a known
    general-tolerance standard, returned as printed; "" when none does."""
    for f in fields:
        for text in (f.value, f.label):
            if text and _STANDARD_RE.search(text):
                return " ".join(text.split())
    return ""
