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
import subprocess
import sys
from pathlib import Path

import fitz

from app.feedback.extract import extract_page, red_spans
from app.feedback.link import link_page
from app.feedback.report import build_checks, marks_json, table_md
from app.feedback.sheet import read_sheet

REPO = Path(__file__).resolve().parent
SUFFIX = "_ballooned_feedback.pdf"


def _client_root():
    """The client root's path is deliberately not in the repo: take it from the
    environment, else from the protected-roots file the guard already reads."""
    env = os.environ.get("SINDRI_CLIENT_ROOT")
    if env:
        return Path(env)
    try:
        from app.eval.review import _protected_roots
        roots = _protected_roots()
    except Exception:   # a broken roots file is "no root", never a traceback with paths
        roots = []
    return roots[0] if roots else None


def _default_pdf_dir():
    root = _client_root()
    return root / "feedback" / "pdf" if root else None


def _original_red(originals_dir, part):
    """Red spans of the part's ORIGINAL drawing (page 0), or None when there is
    no readable original; the page is then reported as unverified."""
    if originals_dir is None:
        return None
    path = Path(originals_dir) / f"{part}.pdf"
    if not path.is_file():
        return None
    try:
        doc = fitz.open(path)
        try:
            return red_spans(doc[0]) if doc.page_count else None
        finally:
            doc.close()
    except Exception:
        return None


def _out_refusal(out):
    """None when --out may hold client remark text, else a fixed sentence (never
    a path: it prints where an agent reads). Not inside a protected root, and
    inside this repo only where git ignores it."""
    out = Path(os.path.abspath(out)).resolve()
    try:
        from app.eval.review import _protected_roots
        roots = [Path(r).resolve() for r in _protected_roots()]
    except Exception:
        return "refusing --out: the protected-roots file cannot be read"
    env = os.environ.get("SINDRI_CLIENT_ROOT")
    if env:
        roots.append(Path(env).resolve())
    if any(out == r or r in out.parents for r in roots):
        return "refusing --out: it must be outside the protected client root"
    if out == REPO or REPO in out.parents:
        probe = (out / "x.table.md").relative_to(REPO)
        ignored = subprocess.run(["git", "check-ignore", "-q", "--no-index", str(probe)],
                                 cwd=REPO).returncode == 0
        if not ignored:
            return "refusing --out: inside the repo it must be a git-ignored path"
    return None


def main(argv=None) -> int:
    # Second line behind the Bash guard, as in export_share.py: an agent
    # session sets CLAUDECODE, and this opens client drawings.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdfs", default=None)
    ap.add_argument("--originals", default=None,
                    help="clean original drawings named <part> plus the drawing extension; "
                         "default: <client root>/corpus/originals")
    ap.add_argument("--sheets", default=str(REPO / "feedback"))
    ap.add_argument("--out", default=str(REPO / "feedback" / "out"))
    a = ap.parse_args(argv)
    refusal = _out_refusal(a.out)
    if refusal:
        print(refusal, file=sys.stderr)
        return 2
    pdf_dir = Path(a.pdfs) if a.pdfs else _default_pdf_dir()
    if pdf_dir is None:
        print("no client root known: pass --pdfs, or set SINDRI_CLIENT_ROOT", file=sys.stderr)
        return 2
    try:
        pdfs = sorted(pdf_dir.glob("*" + SUFFIX))
    except OSError as e:   # type only: the text carries the path
        print(f"cannot read the drawings folder ({type(e).__name__})", file=sys.stderr)
        return 2
    if not pdfs:
        print(f"no *{SUFFIX} under --pdfs", file=sys.stderr)
        return 2
    if a.originals:
        originals = Path(a.originals)
    else:
        root = _client_root()
        originals = root / "corpus" / "originals" if root else None
    out = Path(a.out)
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"cannot prepare the output folder ({type(e).__name__})", file=sys.stderr)
        return 2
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
                pm = extract_page(doc[0], original_red=_original_red(originals, part))
            finally:
                doc.close()
            lr = link_page(pm)
            sheet_data = read_sheet(sheet)
            chk = build_checks(pm, lr, sheet_data)
            (out / f"{part}.marks.json").write_text(
                json.dumps(marks_json(part, pm, lr, chk), ensure_ascii=False, indent=1), encoding="utf-8")
            (out / f"{part}.table.md").write_text(table_md(part, pm, lr, sheet_data, chk), encoding="utf-8")
        except Exception as e:   # type only: the text can hold client paths or content
            print(f"ERROR {part}: could not read ({type(e).__name__})")
            status = 1
            continue
        print(f"{part}: remarks={len(pm.comments)} balloons={len(pm.balloons)} rows={len(sheet_data.rows)}"
              f" links={len(lr.links)} crosses={lr.n_crosses} unresolved={len(lr.unresolved)}"
              f" unused_annots={len(pm.unused_annots)} problems={len(chk['problems'])}"
              + (" unverified" if pm.red_text_unverified else f" red_dropped={pm.red_drawing_spans_dropped}"))
        if chk["problems"]:
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
