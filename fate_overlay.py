"""Draw where every stored row of a drawing ended up: the fate overlay.

Operator tool for the missed-values diagnosis, step A
(docs/plans/2026-12-13-missed-values-diagnosis-design.md §2). It opens client
drawings, so it is NOT in the agent allowlist and must be run from your own
terminal:

    python fate_overlay.py --ids <feedback-drawing-3> --run r6-d1 --run r6-controltest --out ~/fate-overlay

Per drawing it writes one PNG: the clean page at the dump's own scale with

  * confirmed rows: blue box outlines with their balloon number;
  * tray suggestions: violet, labelled with the short name of the drop rule(s)
    that put them there (`stage2` = the generic low-confidence tray reason,
    `table` = drop stage 4);
  * the title box and the notes / marks regions (masked before detection):
    grey, see-through;
  * ruled-table regions (B3b), when the dump stores them: orange;
  * the view outlines (F1.3b), when stored: thin green.

A dump stores no detect-tile geometry, so the tile grid is never drawn; the
tile parse counts (`detect_stats`, D1) are in the counts line instead.

Look where the missed values are: no box at all -> lost before the tray (step
B); violet -> the tray (which rule); grey -> a mask.

It also prints ONE counts-only line per drawing, salted hash only, for the
agent: rows, suggestions by reason, title-box area fraction, table regions,
tile counts, and the layers this dump could not show. The images are client
pixels: the output folder must be outside the protected roots and any git tree.
"""
import argparse
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw

from app.eval.anon import Anonymizer
from app.eval.dump import load_dump
from export_share import (_PRED, ScaleMismatch, check_out_dir, ids_for_hashes,
                          render_at_dump_scale, resolve_runs)

BLUE = (0, 90, 255)
VIOLET = (148, 0, 211)
ORANGE = (255, 140, 0)
GREEN = (0, 150, 0)
GREY = (128, 128, 128)
# See-through, so what a mask hides stays visible under it.
MASK_ALPHA = 90
BOX_WIDTH = 3


def _short_reasons():
    """Tray reason text -> short name. The pipeline stores the reason TEXT on
    a tray row (extract._policy_with_suggestions), not the rule name."""
    from app.pipeline.extract import SUGGESTION_REASON
    from app.pipeline.policy_rules import DROP_REASONS
    from app.pipeline.tables import TABLE_REASON
    out = {text: name for name, text in DROP_REASONS.items()}
    out[SUGGESTION_REASON] = "stage2"
    out[TABLE_REASON] = "table"
    return out


def tray_reasons(c, short=None):
    """The short names of the drop reasons on a tray row, in stored order; a
    row with none (a tray from before reasons were stored) is `unknown`."""
    short = short or _short_reasons()
    names = [short[r] for r in c.review_reasons if r in short]
    return list(dict.fromkeys(names)) or ["unknown"]


def missing_layers(res):
    """The layers this dump cannot show. None on these fields means "not
    measured" (a dump from before the field existed), never "none found"."""
    out = []
    if res.title_box is None:
        out.append("title_box")
    if res.table_regions is None:
        out.append("table_regions")
    if res.view_outlines is None:
        out.append("view_outlines")
    if res.detect_stats is None:
        out.append("detect_stats")
    # No dump stores where the detect tiles were, only how they parsed.
    out.append("tile_grid")
    return out


def _box(b):
    return [round(v) for v in b]


def draw_overlay(im, res):
    """`im` (the clean page at the dump's scale) with every stored layer."""
    base = im.convert("RGBA")
    shade = Image.new("RGBA", base.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    masks = [res.title_box,
             res.notes.region if res.notes is not None else None,
             res.marks.region if res.marks is not None else None]
    for m in masks:
        if m is not None:
            sd.rectangle(_box(m), fill=(*GREY, MASK_ALPHA))
    out = Image.alpha_composite(base, shade).convert("RGB")
    d = ImageDraw.Draw(out)
    for t in res.table_regions or ():
        d.rectangle(_box(t), outline=ORANGE, width=BOX_WIDTH)
    for poly in res.view_outlines or ():
        if poly and len(poly) >= 2:
            pts = [tuple(round(v) for v in p) for p in poly]
            # Thin: an outline is context, not a finding.
            d.line([*pts, pts[0]], fill=GREEN, width=2)
    short = _short_reasons()
    for c in res.suggestions:
        if c.target_region is None:
            continue
        b = _box(c.target_region)
        d.rectangle(b, outline=VIOLET, width=BOX_WIDTH)
        d.text((b[0], b[1] - 12), "+".join(tray_reasons(c, short)), fill=VIOLET)
    for c in res.characteristics:
        if c.target_region is None or c.suggested:
            continue
        b = _box(c.target_region)
        d.rectangle(b, outline=BLUE, width=BOX_WIDTH)
        d.text((b[0], b[1] - 12), str(c.pos), fill=BLUE)
    return out


def counts_line(label, res, page_size):
    """One line, counts and closed words only, keyed by `label` (the salted
    hash): what the operator pastes back to the agent."""
    short = _short_reasons()
    rows = [c for c in res.characteristics if not c.suggested]
    by = Counter(n for c in res.suggestions for n in tray_reasons(c, short))
    by_reason = ",".join(f"{k}:{v}" for k, v in sorted(by.items())) or "none"
    if res.title_box is None:
        tb = "n/a"
    else:
        x0, y0, x1, y1 = res.title_box
        tb = f"{abs(x1 - x0) * abs(y1 - y0) / (page_size[0] * page_size[1]):.3f}"
    tables = "n/a" if res.table_regions is None else str(len(res.table_regions))
    ds = res.detect_stats
    tiles = ("tiles=n/a" if ds is None else
             f"tiles={ds.get('tiles', 0)} tiles_capped={ds.get('capped', 0)} "
             f"tiles_salvaged={ds.get('salvaged', 0)}")
    return (f"fate {label}: rows={len(rows)} suggestions={len(res.suggestions)} "
            f"by_reason={by_reason} title_box_frac={tb} tables={tables} {tiles} "
            f"missing={','.join(missing_layers(res))}")


def overlay_one(dump_path, pdf_path, png_out, label):
    """Write the overlay PNG; return the counts line (raises ScaleMismatch)."""
    dump = load_dump(dump_path)
    res = dump.result
    scale = res.render_scale or dump.scale
    with tempfile.TemporaryDirectory() as tmp:
        render = render_at_dump_scale(pdf_path, scale, tmp)
        with Image.open(render.png_path) as im:
            page = im.convert("RGB")
    draw_overlay(page, res).save(png_out)
    return counts_line(label, res, page.size)


def main(argv=None) -> int:
    # Second line behind the Bash guard, as in export_share: an agent session
    # sets CLAUDECODE, and this tool opens client drawings (CLAUDE.md §1).
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.environ.get("SINDRI_CLIENT_ROOT",
                                                     str(Path.home() / "sindri-client-data")))
    ap.add_argument("--pdfs", help="clean drawings dir (default <root>/corpus/originals)")
    ap.add_argument("--out", required=True, help="folder for the PNGs, outside "
                    "the protected roots and any git tree")
    ap.add_argument("--run", action="append", required=True,
                    help="run dir name under <root>/runs, or a path; repeat to "
                         "search several (the first holding the doc's dump wins)")
    ap.add_argument("--ids", nargs="+", default=[], help="real doc ids")
    ap.add_argument("--hashes", nargs="+", default=[], help="salted ids")
    args = ap.parse_args(argv)
    if not (args.ids or args.hashes):
        print("nothing to draw: give --ids or --hashes", file=sys.stderr)
        return 1

    root = Path(args.root).expanduser()
    out_dir = Path(args.out).expanduser()
    from app.eval.review import ProtectedRootsError, inside_protected
    try:
        check_out_dir(out_dir, root)
        # Every configured protected root, not only --root: the images are
        # client pixels wherever the corpus lives. A broken roots file refuses
        # too (fail closed, as the runner does).
        if inside_protected(out_dir):
            raise ValueError(f"--out {out_dir.resolve()} is inside a protected root")
    except (ValueError, ProtectedRootsError) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    pdfs = Path(args.pdfs) if args.pdfs else root / "corpus" / "originals"
    out_dir.mkdir(parents=True, exist_ok=True)

    anon = Anonymizer()
    failed = 0
    for run_dir, ids, hashes in resolve_runs(root, args.run, args.ids, args.hashes):
        found, bad = ids_for_hashes(run_dir, hashes, anon) if hashes else ([], 0)
        failed += bad
        for doc_id in [*ids, *found]:
            h = anon(doc_id)
            dump_path = run_dir / f"{doc_id}{_PRED}"
            pdf_path = pdfs / f"{doc_id}.pdf"
            if not dump_path.is_file() or not pdf_path.is_file():
                print(f"SKIP {h}: missing "
                      f"{'dump' if not dump_path.is_file() else 'drawing'}",
                      file=sys.stderr)
                failed += 1
                continue
            try:
                print(overlay_one(dump_path, pdf_path,
                                  out_dir / f"{doc_id}_{run_dir.name}.png", label=h),
                      flush=True)
            except ScaleMismatch as e:
                print(f"SKIP {h}: {e}", file=sys.stderr)
                failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
