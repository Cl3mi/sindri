"""Read the client's marked-up feedback PDFs into per-balloon tables.

Operator tool: it opens client drawings, so it is NOT in the agent allowlist
and must be run from your own terminal:

    python read_feedback.py

Pairs <pdfs>/<part>_ballooned_feedback.pdf with <sheets>/<part>_feedback.xlsx
and writes <out>/<part>.marks.json and <out>/<part>.table.md. Defaults: PDFs
in `feedback/pdf` under the client-data root ($SINDRI_CLIENT_ROOT, else the
first root in the protected-roots file the Bash guard reads), sheets in this
repo's git-ignored feedback/, output in feedback/out. The output holds the
client's remark text and our exported values (docs/eval/DATA-HANDLING.md,
"Client feedback"); the terminal gets counts only. Exit 0 all checks pass, 1 a
check failed or a pair was skipped (files still written), 2 refused / nothing
to read.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import fitz

from app.feedback.extract import extract_page
from app.feedback.link import link_page
from app.feedback.report import build_checks, marks_json, table_md
from app.feedback.sheet import read_sheet

REPO = Path(__file__).resolve().parent
SUFFIX = "_ballooned_feedback.pdf"


def _default_pdf_dir():
    """The client root's path is deliberately not in the repo: take it from the
    environment, else from the protected-roots file the guard already reads."""
    env = os.environ.get("SINDRI_CLIENT_ROOT")
    if env:
        return Path(env) / "feedback" / "pdf"
    try:
        from app.eval.review import _protected_roots
        roots = _protected_roots()
    except Exception:   # a broken roots file is "no root", never a traceback with paths
        roots = []
    return roots[0] / "feedback" / "pdf" if roots else None


def main(argv=None) -> int:
    # Second line behind the Bash guard, as in export_share.py: an agent
    # session sets CLAUDECODE, and this opens client drawings.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdfs", default=None)
    ap.add_argument("--sheets", default=str(REPO / "feedback"))
    ap.add_argument("--out", default=str(REPO / "feedback" / "out"))
    a = ap.parse_args(argv)
    pdf_dir = Path(a.pdfs) if a.pdfs else _default_pdf_dir()
    if pdf_dir is None:
        print("no client root known: pass --pdfs, or set SINDRI_CLIENT_ROOT", file=sys.stderr)
        return 2
    pdfs = sorted(pdf_dir.glob("*" + SUFFIX))
    if not pdfs:
        print(f"no *{SUFFIX} under --pdfs", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    status = 0
    for pdf in pdfs:
        part = pdf.name[: -len(SUFFIX)]
        sheet = Path(a.sheets) / f"{part}_feedback.xlsx"
        if not sheet.exists():
            print(f"SKIP {part}: no feedback workbook")
            status = 1
            continue
        try:
            doc = fitz.open(pdf)
            try:
                if doc.page_count < 1:
                    raise ValueError("no pages")
                if doc.page_count != 1:
                    print(f"WARN {part}: {doc.page_count} pages, reading page 1 only")
                pm = extract_page(doc[0])
            finally:
                doc.close()
            lr = link_page(pm)
            rows = read_sheet(sheet)
            chk = build_checks(pm, lr, rows)
            (out / f"{part}.marks.json").write_text(
                json.dumps(marks_json(part, pm, lr, chk), ensure_ascii=False, indent=1), encoding="utf-8")
            (out / f"{part}.table.md").write_text(table_md(part, pm, lr, rows, chk), encoding="utf-8")
        except Exception as e:   # type only: the text can hold client paths or content
            print(f"ERROR {part}: could not read ({type(e).__name__})")
            status = 1
            continue
        print(f"{part}: remarks={len(pm.comments)} balloons={len(pm.balloons)} rows={len(rows)}"
              f" links={len(lr.links)} crosses={lr.n_crosses} unresolved={len(lr.unresolved)}"
              f" problems={len(chk['problems'])}")
        if chk["problems"]:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
