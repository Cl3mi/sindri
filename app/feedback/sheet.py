"""The client's edited copy of our Excel export: values B-E as WE exported
them, the client's fill on rows they touched, their remark in G."""
import re
from dataclasses import dataclass, field
from typing import Dict, List

import openpyxl


@dataclass
class SheetRow:
    pos: int
    char_type: str
    nominal: str
    upper: str
    lower: str
    yellow: bool   # "client-filled": any solid fill (our export applies none)
    remark: str


@dataclass
class UnnumberedRow:
    """A line with content but no usable Pos: typically a characteristic the
    client added, i.e. a region our detection missed."""
    row: int
    char_type: str
    nominal: str
    upper: str
    lower: str
    remark: str


@dataclass
class DuplicateRow:
    """A later row repeating a Pos already seen: dropped from `rows`, kept here
    so its remark is never lost."""
    row: int
    pos: int
    char_type: str
    nominal: str
    upper: str
    lower: str
    remark: str


@dataclass
class Sheet:
    rows: Dict[int, SheetRow] = field(default_factory=dict)
    duplicate_pos: List[int] = field(default_factory=list)
    rows_without_pos: List[UnnumberedRow] = field(default_factory=list)
    duplicate_rows: List[DuplicateRow] = field(default_factory=list)
    sheet_name: str = ""


def _is_client_filled(cell):
    fill = cell.fill
    if not fill or fill.fill_type != "solid":
        return False
    c = fill.fgColor
    # white is how a user "clears" a fill; it is not a mark
    if c.type == "rgb" and str(c.rgb).upper().endswith("FFFFFF"):
        return False
    if c.type == "indexed" and c.indexed == 9:
        return False
    return True


def _s(v):
    return "" if v is None else str(v).strip()


def _parse_pos(v):
    """int (not bool), a whole float, or text like '4' / '4.0'; anything else is no Pos."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    if isinstance(v, str):
        t = v.strip()
        if re.fullmatch(r"\d+(\.0+)?", t):
            return int(t.split(".")[0])
    return None


def read_sheet(path) -> Sheet:
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["Inspection"] if "Inspection" in wb.sheetnames else wb.worksheets[0]
    out = Sheet(sheet_name=ws.title)
    dups = set()
    for r in range(3, ws.max_row + 1):
        cells = [ws.cell(row=r, column=c) for c in range(1, 8)]
        pos = _parse_pos(cells[0].value)
        b, c, d, e, _, g = (_s(cells[i].value) for i in (1, 2, 3, 4, 5, 6))
        if pos is None:
            if any((b, c, d, e, g, _s(cells[5].value))):
                out.rows_without_pos.append(UnnumberedRow(r, b, c, d, e, g))
            continue
        if pos in out.rows:
            dups.add(pos)
            out.duplicate_rows.append(DuplicateRow(r, pos, b, c, d, e, g))
            continue
        out.rows[pos] = SheetRow(pos, b, c, d, e,
                                 yellow=any(_is_client_filled(x) for x in cells), remark=g)
    out.duplicate_pos = sorted(dups)
    return out
