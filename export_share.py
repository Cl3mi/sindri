"""Write OUR ballooned PDF + Excel for chosen drawings, from a predict run's dumps.

Operator tool: it opens client drawings, so it is NOT in the agent allowlist and
must be run from your own terminal. It renders exactly what the app would export
-- confirmed rows only (tray suggestions are never written), via the same
write_workbook / render_ballooned_pdf the export route uses -- but straight from
the prediction dump, so no review session is needed.

The usual route: an agent runs `python -m app.eval.share_select` (hashes only)
and hands you one command:

    python export_share.py --manifest <manifest.json> --out ~/client-share

Or by hand, one run at a time:

    python export_share.py --run r4-control --hashes 8e5fb4d8 f1639571 --out ~/client-share

Or single drawings by real part number, without naming the run (the shipped-policy
controls are searched, dev first):

    python export_share.py --ids <part-number> <feedback-drawing-1> --out ~/client-share

Every export renumbers and re-places every balloon in blank space on the page, so
dumps taken before those existed come out as a fresh run would. It does NOT
re-read, re-parse or re-apply the review policy: values are as the dump has them.
The plain-rectangle filter follows the pipeline's switch -- OFF by default since
r6 (docs/plans/2026-12-01-d1-result.md); SINDRI_DROP_PLAIN_RECTS=1 drops boxed
note numbers / datum letters / basic dimensions again. --keep-boxed forces it off.
Drop stage 4 (B3b, rows inside ruled tables to the tray, so never exported) is
applied on this tool's own render, following the pipeline's switch, so a share
pack stops ballooning tables even from a dump predicted before B3b shipped.

--run is a run directory name under <root>/runs, or a path. Hashes are the ids
`runner summary` prints; they resolve here against the dumps, so no real part
number is needed (--ids takes real ids instead). The output folder must be
outside the protected root and any git tree. Terminal output is hashes only.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Optional

from PIL import Image

from app.eval.anon import Anonymizer
from app.eval.dump import load_dump
from app.excel import write_workbook
from app.pipeline import boxes as bx
from app.pipeline.ballooned_pdf import render_ballooned_pdf
from app.pipeline.place import InkMap, number_characteristics, place_balloons
from app.pipeline.render import render_page

_PRED = ".pred.json"
# Searched, in order, when --ids/--hashes come without --run.
DEFAULT_RUNS = ("r4-control", "r4-controltest")


# A render at the dump's scale reproduces it to float precision (render_page
# only computes dpi / 72), so anything above rounding noise is a real clamp.
_SCALE_TOL = 1e-6


class ScaleMismatch(RuntimeError):
    """The drawing no longer renders at the scale its dump was predicted at
    (the pixel budget clamps it now), so the stored pixel boxes and a fresh
    render are in different frames."""


def render_at_dump_scale(pdf_path, scale: float, out_dir):
    """The page rendered at the dump's own scale, so the stored pixel boxes
    land on it. Raises ScaleMismatch when the pixel budget clamps the render
    to another scale: comparing boxes across two frames would mislead."""
    # The float dpi, not a rounded one: a clamped dump's scale is not an
    # integer dpi, and rounding would render a slightly different page.
    render = render_page(pdf_path, dpi=scale * 72.0, out_dir=out_dir)
    if abs(render.scale - scale) > _SCALE_TOL * scale:
        raise ScaleMismatch(
            f"render scale {render.scale:.4f} != dump scale {scale:.4f}")
    return render


def resolve_runs(root, run_args, ids=(), hashes=()):
    """[(run_dir, ids, hashes)]: one job per id or hash, in the first run that
    holds its dump (a doc lives in one split); runs[0] when none does, so the
    job reports the doc as missing rather than vanishing."""
    root = Path(root)
    runs = [Path(r) if Path(r).is_dir() else root / "runs" / r for r in run_args]
    jobs = []
    for doc_id in ids:
        run = next((r for r in runs if (r / f"{doc_id}{_PRED}").is_file()), runs[0])
        jobs.append((run, [doc_id], []))
    anon = Anonymizer()
    for h in hashes:
        run = next((r for r in runs if any(anon(p.name[:-len(_PRED)]) == h
                                           for p in r.glob(f"*{_PRED}"))), runs[0])
        jobs.append((run, [], [h]))
    return jobs


def ids_for_hashes(run_dir, hashes, anon=None):
    """(doc ids, n unresolved): salted hashes resolved against `run_dir`'s
    dumps, so no real part number is ever typed. An unresolved hash is
    printed as itself only."""
    anon = anon or Anonymizer()
    by_hash = {anon(p.name[:-len(_PRED)]): p.name[:-len(_PRED)]
               for p in Path(run_dir).glob(f"*{_PRED}")}
    ids, failed = [], 0
    for h in hashes:
        if h in by_hash:
            ids.append(by_hash[h])
        else:
            print(f"SKIP {h}: no dump in {Path(run_dir).name} hashes to this id",
                  file=sys.stderr)
            failed += 1
    return ids, failed


def check_out_dir(out, root) -> None:
    """Refuse an output folder inside the protected root or inside any git
    tree (raises ValueError). Both tools write client drawings and values, and
    either place would put them where the guard or a commit can reach them."""
    out = Path(out).expanduser().resolve()
    root = Path(root).expanduser().resolve()
    if out == root or root in out.parents:
        raise ValueError(f"--out {out} is inside the protected root {root}")
    for p in (out, *out.parents):
        g = p / ".git"
        # A file is a linked worktree; a directory counts only with HEAD. A
        # stray EMPTY `.git` dir (sandboxes and tools leave them in /tmp and
        # the home directory) is no repository, and treating it as one
        # refused every folder beneath it.
        if g.is_file() or (g.is_dir() and (g / "HEAD").exists()):
            raise ValueError(f"--out {out} is inside the git tree at {p}")


def refresh_result(rows, pdf_path, scale: float, drop_boxed: bool = None,
                   suggestions=(), strict: bool = False, page_out=None, views_out=None,
                   v2_views_out=None, v3_stats_out=None, rule: str = "v4",
                   placement: str = "ring", place_stats_out=None,
                   drop_tables: Optional[bool] = None, table_stats_out=None):
    """(rows, suggestions, n_dropped): the stored rows AND tray suggestions as
    a fresh run would deliver them -- minus those inside a plain rectangle
    (when `drop_boxed`; n_dropped counts both), confirmed rows renumbered, and
    every balloon re-placed in blank space on the page: the confirmed rows
    first, then the suggestions in their own pass, as extract.py does, so a
    suggestion can never push a real balloon off its callout. Suggestions
    keep pos 0.

    The page is rendered at the dump's own scale, because the stored boxes are
    pixels at that scale; a mismatch (budget clamp changed) leaves everything
    untouched rather than compare boxes in the wrong frame -- or, with
    `strict`, raises ScaleMismatch. `page_out` keeps a copy of that render,
    so a caller showing the page gets exactly the frame the boxes were
    checked against. `views_out`, a dict, is filled with the `views`,
    `views_method` and `title_box` the rows were numbered with, so a bundle can
    store what the review UI must renumber by. `v2_views_out` gets v2's views
    (the unchanged control) and `v3_stats_out`, a dict, v3's island/membership
    counts, so F1.3a can be measured against v2.

    `rule` "v4" (the default, and what ships) numbers by v2's views plus each
    ink view's outline (F1.3b, `views.view_outlines`; `views_out` gets them as
    `view_outlines`, aligned with `views`). "v2" is the measured control: the
    same views, no outlines (`view_outlines` None). Both set every row's `view`
    to None so a stale part can never leak in. "v3" (ink parts, F1.3a) was
    measured and NOT kept (docs/plans/2026-12-07-f1.3a-parts-result.md); it
    stays only for a visual comparison (`--numbering v3`), and nothing in the
    product passes it. "banded" uses no views at all: the order every export
    made before F1 carried, which is what the client crossed balloons on in
    feedback round 1, so feedback_class_check can match their numbers.

    `drop_boxed` None follows the pipeline's own switch
    (`drop_plain_rectangles_enabled`, OFF by default since r6): an export that
    dropped what the run kept would hand the client fewer balloons than the run.

    `placement` "ring" (the default) is the shipped rule, F3.2's `ring-v3`: the
    outer band's bubbles sit on a ring just outside each view's outline, in
    number order, no leader crosses another or runs over a value (overlapping
    callouts excepted, as one cluster), and a bubble sits on whitespace unless
    the page has none within 240 pt. "ring-v3" names it explicitly, "ring-v2"
    is F3.1 and "ring-v1" F3 as measured; the ring needs v4's outlines, so
    under any other rule there is no ring, but ring-v2/v3 still guard the
    nearest search and the last resort.
    "nearest" is the pre-F3 placement, kept for the visual comparison. The
    suggestions' pass gets the confirmed rows as `prior`, so a tray leader
    cannot cross or cover a delivered one. `place_stats_out`, a dict, gets the
    ring pass's `ring_bubbles`, `ring_fallback`, `radius_px`, `forced`,
    `forced_ids`, `v2_failed`, and ring-v3's `stretched`, `forced_on_ink`,
    `forced_on_ink_ids` and `v3_failed` (of the confirmed rows' pass).

    `drop_tables` None (the default) follows the pipeline's switch
    (`tables.ACTIVE_TABLE_DROP`, on since B3b shipped), as `drop_boxed`
    does; when on it applies drop stage 4 (B3b) on
    this render: confirmed rows inside a ruled table join the suggestions,
    tagged as the pipeline tags them, BEFORE numbering, so a share pack or
    campaign bundle stops ballooning tables with no GPU run. A moved row is
    not a dropped one, so n_dropped does not count it; `table_stats_out`, a
    dict, gets `tables` (regions found, None when not looked for) and
    `to_tray`, and `views_out` gets the regions as `table_regions`. False
    reproduces an export made before B3b (feedback_class_check's round-1
    numbers, numbering_check's recorded measurements)."""
    if rule not in ("banded", "v2", "v3", "v4"):
        raise ValueError(f"unknown numbering rule {rule!r}")
    if placement not in ("ring", "ring-v1", "ring-v2", "ring-v3", "nearest"):
        raise ValueError(f"unknown placement {placement!r}")
    if drop_boxed is None:
        from app.pipeline.extract import drop_plain_rectangles_enabled
        drop_boxed = drop_plain_rectangles_enabled()
    if drop_tables is None:
        from app.pipeline import tables as _tables
        drop_tables = bool(_tables.ACTIVE_TABLE_DROP)
    rows, suggestions = list(rows), list(suggestions)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            render = render_at_dump_scale(pdf_path, scale, tmp)
        except ScaleMismatch as e:
            if strict:
                raise
            print(f"WARN {e}: rows left as stored", file=sys.stderr)
            return rows, suggestions, 0
        if page_out is not None:
            shutil.copyfile(render.png_path, page_out)
        with Image.open(render.png_path) as im:
            im = im.convert("RGB")
            rects = bx.find_plain_rectangles(im) if drop_boxed else []
            ink = InkMap.from_image(im)
            from app.pipeline import title_block as tb
            from app.pipeline.numbering import point_of
            from app.pipeline.views import detect_views, detect_views_v3, view_outlines
            region = tb.locate_title_block(im)
            title_box = tuple(region.outer_box) if region is not None else None

            def unboxed(cs):
                return [c for c in cs
                        if not (c.target_region and bx.in_plain_rectangle(c.target_region, rects))]
            kept, kept_s = unboxed(rows), unboxed(suggestions)
            # Drop stage 4 (B3b) after the boxed drop, as extract.py runs it
            # after the policy: on the page as rendered here (unmasked, the
            # title block is a table too), and before views and numbering.
            table_regions, moved = None, 0
            if drop_tables:
                from app.pipeline import tables
                # None on a CV failure: reported as not measured, nothing moves.
                found = tables.table_regions_or_none(im)
                if found is not None:
                    table_regions = [tuple(r) for r in found]
                    kept, kept_s, moved = tables.move_table_rows(kept, kept_s,
                                                                 table_regions)
            if table_stats_out is not None:
                table_stats_out.update(
                    tables=None if table_regions is None else len(table_regions),
                    to_tray=moved)
            # Views come from the rows that SURVIVE the boxed drop, as in
            # extract.py (which detects after its policy drop): a dropped row's
            # anchor must not shape the clusters the survivors are numbered by.
            rows_for_views = [*kept, *kept_s]
            outlines = None
            if rule == "banded":
                views = views_method = None
                members = [None] * len(rows_for_views)
            elif rule in ("v2", "v4"):
                views, views_method = detect_views(
                    im, title_box, [point_of(c) for c in rows_for_views], scale)
                members = [None] * len(rows_for_views)
                # Clusters have no ink to trace, hence no outlines.
                if rule == "v4" and views_method == "ink":
                    outlines = view_outlines(im, title_box, views, scale)
            else:
                views, views_method, members = detect_views_v3(
                    im, title_box, [point_of(c) for c in rows_for_views], scale,
                    stats=v3_stats_out)
            # F1.3a: each row keeps its ink part, suggestions included, so a
            # confirmed suggestion joins its own part in the review UI.
            for c, m in zip(rows_for_views, members):
                c.view = m
            if v2_views_out is not None:
                v2_views_out["views"], v2_views_out["views_method"] = detect_views(
                    im, title_box, [point_of(c) for c in rows_for_views], scale)
        pr = render.page_rect
        short_side = min(pr[2] - pr[0], pr[3] - pr[1])

    kept = number_characteristics(kept, views=views, title_box=title_box,
                                  outlines=outlines)
    # Outlines only exist under v4, so v2/v3/banded get no ring whatever
    # `placement` says (ring-v2/ring-v3 still guard the nearest search for them).
    # Suggestions never take the ring (tray rows).
    place_balloons(kept, dpi=scale * 72.0, ink=ink, short_side_pt=short_side,
                   views=views, title_box=title_box, outlines=outlines,
                   placement=placement, stats=place_stats_out)
    place_balloons(kept_s, dpi=scale * 72.0, ink=ink, short_side_pt=short_side,
                   placement=placement, prior=kept)
    if views_out is not None:
        views_out.update(views=views, views_method=views_method, title_box=title_box,
                         view_outlines=outlines, table_regions=table_regions)
    return kept, kept_s, len(rows) + len(suggestions) - len(kept) - len(kept_s)


def refresh_rows(rows, pdf_path, scale: float, drop_boxed: bool = None,
                 rule: str = "v4", placement: str = "ring",
                 drop_tables: Optional[bool] = None):
    """(rows, n_dropped): refresh_result for confirmed rows only -- what the
    client-share export writes (it never exports suggestions, so a table row
    moved to the tray is simply not exported)."""
    kept, _, n = refresh_result(rows, pdf_path, scale, drop_boxed, rule=rule,
                                placement=placement, drop_tables=drop_tables)
    return kept, n


def export_one(dump_path: Path, pdf_path: Path, out_dir: Path,
               keep_boxed: bool = False, rule: str = "v4", stem=None,
               placement: str = "ring") -> tuple:
    dump = load_dump(dump_path)
    res = dump.result
    rows = [c for c in res.characteristics if not c.suggested]
    scale = res.render_scale or dump.scale
    rows, _ = refresh_rows(rows, pdf_path, scale,
                           drop_boxed=False if keep_boxed else None, rule=rule,
                           placement=placement)
    stem = stem or dump.doc_id
    xlsx = out_dir / f"{stem}.xlsx"
    pdf = out_dir / f"{stem}_ballooned.pdf"
    write_workbook(rows, xlsx, notes=res.notes, marks=res.marks,
                   title_block=res.title_block)
    # render_ballooned_pdf takes dpi and divides by 72; the render clamps dpi on
    # large sheets, so hand it the scale the dump was produced at.
    render_ballooned_pdf(pdf_path, rows, dpi=scale * 72.0, out_path=pdf)
    return xlsx, pdf, len(rows)


def export_run(run_dir: Path, pdfs: Path, out_dir: Path, ids=(), hashes=(),
               keep_boxed: bool = False, rule: str = "v4", used=None,
               placement: str = "ring") -> int:
    """Export ids/hashes from one run dir; returns the number that failed.
    `used` is the set of file stems already written into `out_dir`."""
    used = set() if used is None else used
    anon = Anonymizer()
    run_dir = Path(run_dir)
    found, failed = ids_for_hashes(run_dir, hashes, anon) if hashes else ([], 0)
    ids = [*ids, *found]
    for doc_id in ids:
        dump_path = run_dir / f"{doc_id}{_PRED}"
        pdf_path = pdfs / f"{doc_id}.pdf"
        if not dump_path.is_file() or not pdf_path.is_file():
            print(f"SKIP {anon(doc_id)}: missing "
                  f"{'dump' if not dump_path.is_file() else 'drawing'}", file=sys.stderr)
            failed += 1
            continue
        # The same drawing can be both a feedback part and a dev pick, from two
        # run dirs; one pair used to overwrite the other (F1.3a's renders).
        stem = doc_id if doc_id not in used else f"{doc_id}_{run_dir.name}"
        used.add(stem)
        _, _, n = export_one(dump_path, pdf_path, out_dir, keep_boxed, rule, stem=stem,
                             placement=placement)
        print(f"ok   {anon(doc_id)}: {n} rows")
    return failed


def main(argv=None) -> int:
    # Second line behind the Bash guard: an agent session sets CLAUDECODE,
    # and this tool opens client drawings (CLAUDE.md §1). Before argparse,
    # so not even the arguments are looked at.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.environ.get("SINDRI_CLIENT_ROOT",
                                                     str(Path.home() / "sindri-client-data")))
    ap.add_argument("--pdfs", help="clean drawings dir (default <root>/corpus/originals)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--manifest", help="json from share_select: {runs:[{run,hashes}]}")
    ap.add_argument("--run", action="append",
                    help="run dir name under <root>/runs, or a path; repeat to search "
                         f"several (default for --ids/--hashes: {', '.join(DEFAULT_RUNS)})")
    ap.add_argument("--keep-boxed", action="store_true",
                    help="never drop rows inside plain rectangles (the default "
                         "unless SINDRI_DROP_PLAIN_RECTS=1)")
    ap.add_argument("--numbering", choices=("v4", "v2", "v3"), default="v4",
                    help="v4 ships; v2 is the measured control; v3 (F1.3a ink parts) "
                         "was measured and not kept, so it is for the visual "
                         "comparison only, never the client")
    ap.add_argument("--placement",
                    choices=("ring", "ring-v3", "ring-v2", "ring-v1", "nearest"),
                    default="ring",
                    help="ring = the shipped rule (ring-v3); ring-v2 = F3.1; "
                         "ring-v1 = F3; nearest = pre-F3")
    ap.add_argument("--ids", nargs="+", default=[], help="real doc ids")
    ap.add_argument("--hashes", nargs="+", default=[], help="salted ids")
    args = ap.parse_args(argv)

    root = Path(args.root).expanduser()
    pdfs = Path(args.pdfs) if args.pdfs else root / "corpus" / "originals"
    jobs = []     # (run_dir, ids, hashes)
    if args.manifest:
        for entry in json.loads(Path(args.manifest).read_text(encoding="utf-8"))["runs"]:
            jobs.append((root / "runs" / entry["run"], [], entry["hashes"]))
    if args.ids or args.hashes:
        jobs += resolve_runs(root, args.run or DEFAULT_RUNS, args.ids, args.hashes)
    if not jobs or not any(i or h for _, i, h in jobs):
        print("nothing to export: give --manifest, or --ids/--hashes (optionally "
              "with --run)", file=sys.stderr)
        return 1

    out_dir = Path(args.out).expanduser()
    try:
        check_out_dir(out_dir, root)
    except ValueError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    used = set()
    failed = sum(export_run(r, pdfs, out_dir, ids, hashes, args.keep_boxed,
                            args.numbering, used, args.placement)
                 for r, ids, hashes in jobs)
    print(f"\n{len(list(out_dir.glob('*.xlsx')))} drawing/Excel pairs in {out_dir}"
          + (f"  ({failed} FAILED -- see above)" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
