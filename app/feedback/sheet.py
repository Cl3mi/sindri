"""The client's edited copy of our Excel export: values B-E as WE exported
them, the client's yellow fill on rows they touched, their remark in G."""
from dataclasses import dataclass

import openpyxl


@dataclass
class SheetRow:
    pos: int
    char_type: str
    nominal: str
    upper: str
    lower: str
    yellow: bool
    remark: str


def _is_yellow(cell):
    fill = cell.fill
    if not fill or not fill.fill_type:
        return False
    c = fill.fgColor
    if c.type == "rgb":
        return str(c.rgb).upper().endswith("FFFF00")
    return c.type == "indexed" and c.indexed in (5, 13)


def _s(v):
    return "" if v is None else str(v).strip()


def read_sheet(path):
    wb = openpyxl.load_workbook(path)
    ws = wb["Inspection"] if "Inspection" in wb.sheetnames else wb.worksheets[0]
    rows = {}
    for r in range(3, ws.max_row + 1):
        a = ws.cell(row=r, column=1).value
        try:
            pos = int(a)
        except (TypeError, ValueError):
            continue
        cells = [ws.cell(row=r, column=c) for c in range(1, 8)]
        rows[pos] = SheetRow(pos, *(_s(cells[i].value) for i in (1, 2, 3, 4)),
                             yellow=any(_is_yellow(c) for c in cells), remark=_s(cells[6].value))
    return rows
