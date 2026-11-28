"""Count, per candidate rule, how its firings on an exported drawing line up
with the positions the client crossed out in feedback round 1 (spec §3.4).

Pure: the operator CLI (feedback_class_check.py) rebuilds the exported rows
from a dump and the drawing, and reads the feedback reader's own outputs.
Counts only. A part whose rows do not reproduce the exported table is
`measured: false` -- a join that cannot be checked is never evidence."""
import re
from typing import Dict, List, Sequence, Set, Tuple

from app.models import Characteristic
from app.pipeline.policy_rules import DROP_RULES, FLAG_RULES

_ROW = re.compile(r"^\|\s*(\d+)\s*\|")
_SPLIT = re.compile(r"(?<!\\)\|")
# table_md's columns: Pos, Merkmal, Nennmaß, O-TOL, U-TOL, yellow, Excel G,
# PDF verdict, PDF remark(s), method.
_MERKMAL, _NOMINAL, _YELLOW, _EXCEL_G, _REMARK, _METHOD = 1, 2, 5, 6, 8, 9


def _unescape(cell: str) -> str:
    """Undo report._cell: `\\|` back to `|`, `<br>` back to a newline."""
    return cell.replace("\\|", "|").replace("<br>", "\n")


def table_rows(md: str) -> Dict[int, Dict]:
    """{pos: {nominal, merkmal, yellow, remarked}} from the reader's
    table.md. `remarked` = a non-empty Excel G, PDF remark or method cell: the
    client said or drew something at that balloon (a text-less arrow counts),
    whether or not they crossed it."""
    out = {}
    for line in md.splitlines():
        if _ROW.match(line):
            cells = [_unescape(x.strip())
                     for x in _SPLIT.split(line.strip()[1:-1])]
            out[int(cells[0])] = {
                "nominal": cells[_NOMINAL], "merkmal": cells[_MERKMAL],
                "yellow": bool(cells[_YELLOW]),
                "remarked": bool(cells[_EXCEL_G] or cells[_REMARK] or cells[_METHOD])}
    return out


def crossed_positions(marks: Dict) -> Set[int]:
    """Positions the client crossed out. The reader sets verdict "discard"
    only for a cross that hit a balloon, so that is the whole signal."""
    crossed = set()
    for link in marks.get("links", []):
        if link.get("verdict") == "discard":
            crossed |= set(link.get("balloon_pos") or [])
    return crossed


def _fires(name: str, c: Characteristic, rows: List[Characteristic]) -> bool:
    return FLAG_RULES[name](c) if name in FLAG_RULES else DROP_RULES[name](c, rows)


def _mismatches(rows: List[Characteristic],
                table: Dict[int, Dict]) -> Tuple[int, int]:
    """(rows that differ from the exported table, yellow rows accepted
    despite a difference). Compared by nominal AND Merkmal so equal nominals
    at swapped positions cannot pass. A YELLOW row (the client edited it) is
    exempt from the value comparison as long as its nominal OR Merkmal still
    matches: an edit usually touches one cell or only the tolerances, while
    a swap changes both. Its pos must exist either way. Without the
    exemption a client-edited cell would make the whole part not measured."""
    exported = {c.pos: c for c in rows}
    bad = exempt = 0
    for p in set(exported) | set(table):
        c, t = exported.get(p), table.get(p)
        if c is None or t is None:
            bad += 1
            continue
        nom = (c.nominal or "").strip() == t["nominal"]
        mer = (c.char_type or "").strip() == t["merkmal"]
        if t["yellow"]:
            bad += not (nom or mer)
            exempt += not (nom and mer)
        elif not (nom and mer):
            bad += 1
    return bad, exempt


def part_counts(rows: List[Characteristic], marks: Dict, table: Dict[int, Dict],
                names: Sequence[str]) -> Dict:
    mismatch, exempt = _mismatches(rows, table)
    if mismatch:
        return {"measured": False, "mismatch": mismatch}
    crossed = crossed_positions(marks)
    out = {"measured": True, "n_rows": len(rows), "n_crossed": len(crossed),
           "n_yellow_exempt": exempt, "rules": {}}
    for name in names:
        fired = {c.pos for c in rows if _fires(name, c, rows)}
        if name in FLAG_RULES:
            # A flag keeps a row in review: firing on a kept row is the goal,
            # on a crossed row the bad case.
            out["rules"][name] = {"fired": len(fired),
                                  "on_crossed": len(fired & crossed),
                                  "on_kept": len(fired - crossed)}
            continue
        miss = fired - crossed
        remarked = {p for p in miss if table[p]["remarked"]}
        out["rules"][name] = {
            "fired": len(fired),
            "hit_crossed": len(fired & crossed),
            # remarked but uncrossed may be a request ("leave these out by
            # default"), not an error: a human reads these. Only untouched
            # firings count against a rule.
            "misfire_remarked": len(remarked),
            "misfire_untouched": len(miss - remarked),
        }
    return out
