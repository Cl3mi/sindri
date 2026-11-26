"""Join a page's links with the feedback sheet: checks, marks JSON, table.

Output carries the client's remark text and OUR exported values only -- never
other drawing text (extract.py keeps only red and blue spans) -- by the
operator's decision of 2026-11-26 (docs/eval/DATA-HANDLING.md, "Client
feedback"). It is written under the git-ignored feedback/out.
"""
from dataclasses import asdict
from math import hypot

from . import crosses, extract, link
from .geom import centre
from .sheet import SheetRow


def thresholds():
    """Every tuning knob the run used, merged from the three modules that own
    them; a test fails if a module gains a numeric constant not listed here."""
    return {**extract.EXTRACT_THRESHOLDS, **crosses.THRESHOLDS, **link.THRESHOLDS}


def build_checks(pm, lr, sheet):
    rows = sheet.rows
    found = [b.pos for b in pm.balloons]
    dup = sorted({p for p in found if found.count(p) > 1})
    missing = sorted(set(rows) - set(found))
    extra = sorted(set(found) - set(rows))
    consumed = {m for l in lr.links for m in l.mark_ids}
    unaccounted = sorted({m.id for m in pm.marks} - consumed - set(lr.unused_marks))
    unlinked = sorted({c.id for c in pm.comments} - {l.comment_id for l in lr.links})
    spans = sum(c.n_spans for c in pm.comments)
    multi = [l.id for l in lr.links if l.method == "cross" and len(l.balloon_pos) > 1]
    problems = []
    if missing:
        problems.append(f"sheet rows with no balloon on the page: {missing}")
    if extra:
        problems.append(f"balloons with no sheet row: {extra}")
    if dup:
        problems.append(f"balloon numbers found more than once: {dup}")
    if sheet.duplicate_pos:
        problems.append(f"sheet Pos values found more than once (first row kept): {sheet.duplicate_pos}")
    if spans != pm.n_red_spans:
        problems.append(f"red spans {pm.n_red_spans} != spans in remarks {spans}")
    if unaccounted:
        problems.append(f"marks neither linked nor listed unused: {unaccounted}")
    if unlinked:
        problems.append(f"remarks in no link: {unlinked}")
    if pm.unmatched_blue_digits:
        problems.append(f"{pm.unmatched_blue_digits} blue number(s) with no balloon circle: "
                        "every blue number on our export should be a balloon")
    if pm.red_text_unverified:
        problems.append("no original drawing found: red drawing text may be in this output (--originals)")
    if pm.n_pages != 1:
        problems.append(f"file has {pm.n_pages} pages: only page 1 was read")
    if pm.rotation:
        problems.append(f"page rotated {pm.rotation} deg: annotation and text coordinates may disagree")
    return {"n_balloons": len(found), "n_rows": len(rows), "missing_pos": missing,
            "extra_pos": extra, "duplicate_pos": dup,
            "sheet": sheet.sheet_name, "duplicate_sheet_pos": list(sheet.duplicate_pos),
            "rows_without_pos": [r.row for r in sheet.rows_without_pos], "n_red_spans": pm.n_red_spans,
            "spans_in_remarks": spans, "n_annots": pm.n_annots,
            "n_pages": pm.n_pages, "unmatched_blue_digits": pm.unmatched_blue_digits,
            "red_drawing_spans_dropped": pm.red_drawing_spans_dropped,
            "red_text_unverified": pm.red_text_unverified,
            "multi_balloon_crosses": multi,
            "unused_annots": list(pm.unused_annots), "unused_marks": list(lr.unused_marks),
            "unaccounted_marks": unaccounted, "unlinked_remarks": unlinked,
            "n_unresolved": len(lr.unresolved), "problems": problems}


def marks_json(part, pm, lr, chk):
    return {"kind": "feedback-marks", "part": part, "thresholds": thresholds(),
            "comments": [asdict(c) for c in pm.comments],
            "balloons": [asdict(b) for b in pm.balloons],
            "marks": [asdict(m) for m in pm.marks],
            "links": [asdict(l) for l in lr.links],
            "unresolved": list(lr.unresolved), "checks": chk}


def _cell(v):
    text = str(v).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("|", "\\|").replace("\n", "<br>")


def _nearest(balloons, p, k=3):
    return [b.pos for b in sorted(balloons, key=lambda b: hypot(b.centre[0] - p[0], b.centre[1] - p[1]))[:k]]


def table_md(part, pm, lr, sheet, chk):
    rows = sheet.rows
    text = {c.id: c.text for c in pm.comments}
    bbox = {c.id: c.bbox for c in pm.comments}
    by_pos = {}   # pos -> [(link, method shown)]
    for l in lr.links:
        for p in l.balloon_pos:
            by_pos.setdefault(p, []).append((l, l.method))
        for p in l.balloon_candidates:   # a tied head has no balloon_pos: show it on each candidate
            by_pos.setdefault(p, []).append((l, "ambiguous (tied)"))
    out = [f"# Feedback {part}", "",
           f"checks: {'OK' if not chk['problems'] else 'PROBLEMS'}"
           f" (balloons {chk['n_balloons']}, sheet rows {chk['n_rows']}, unresolved {chk['n_unresolved']})"]
    out += [f"- {p}" for p in chk["problems"]]
    out += ["", "| Pos | Merkmal | Nennmaß | O-TOL | U-TOL | yellow | Excel G | PDF verdict | PDF remark(s) | method |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for pos in sorted(set(rows) | set(by_pos)):
        # a balloon with no sheet row still shows its remarks (cells left empty)
        r, ls = rows.get(pos) or SheetRow(pos, "", "", "", "", False, ""), by_pos.get(pos, [])
        cells = (pos, r.char_type, r.nominal, r.upper, r.lower, "Y" if r.yellow else "", r.remark,
                 ", ".join(sorted({l.verdict for l, _ in ls if l.verdict})),
                 " / ".join(text[l.comment_id] for l, _ in ls if l.comment_id),
                 ", ".join(m for _, m in ls))
        out.append("| " + " | ".join(_cell(c) for c in cells) + " |")

    def where(l):
        if l.region:
            return centre(l.region)
        if l.comment_id:
            return centre(bbox[l.comment_id])
        tied = [b.centre for b in pm.balloons if b.pos in (l.balloon_pos or l.balloon_candidates)]
        # never (0, 0): that would list whatever sits in the page corner
        return tied[0] if tied else None

    def section(title, ls):
        out.extend(["", f"## {title} ({len(ls)})"])
        for l in ls:
            remark = text[l.comment_id] if l.comment_id else "(no remark)"
            cands = " | candidates: " + " / ".join(text[c] for c in l.candidates) if l.candidates else ""
            tied = f" | balloons tied: {l.balloon_candidates}" if l.balloon_candidates else ""
            out.append(f"- {l.id} [{l.method}] {_cell(remark)}{_cell(cands)}{tied}"
                       + (f" — near balloons {_nearest(pm.balloons, w)}" if (w := where(l)) else ""))

    section("region_no_balloon", [l for l in lr.links if not l.balloon_pos and not l.ambiguous
                                  and l.method not in ("unanchored", "cross")])
    section("ignore_region (cross over no balloon)", [l for l in lr.links if l.verdict == "ignore_region"])
    section("crosses over several balloons", [l for l in lr.links if l.id in chk["multi_balloon_crosses"]])
    section("unanchored remarks", [l for l in lr.links if l.method == "unanchored"])
    unresolved = set(lr.unresolved)
    section("unresolved", [l for l in lr.links if l.id in unresolved])
    out.extend(["", f"## duplicate Pos rows (later rows) ({len(sheet.duplicate_rows)})"])
    for r in sheet.duplicate_rows:
        out.append(f"- row {r.row}: Pos {r.pos} | {_cell(r.char_type)} | {_cell(r.nominal)} | {_cell(r.upper)}"
                   f" | {_cell(r.lower)} | Excel G: {_cell(r.remark)}")
    out.extend(["", f"## rows the client added without a Pos ({len(sheet.rows_without_pos)})"])
    for r in sheet.rows_without_pos:
        out.append(f"- row {r.row}: {_cell(r.char_type)} | {_cell(r.nominal)} | {_cell(r.upper)}"
                   f" | {_cell(r.lower)} | Excel G: {_cell(r.remark)}")
    return "\n".join(out) + "\n"
