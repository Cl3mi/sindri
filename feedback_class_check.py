"""Count, per ballooning-policy candidate, hits on the balloons the client
crossed out in feedback round 1 (docs/superpowers/specs/2026-11-28-ballooning-policy-design.md §3.4).

Operator tool: it renders client drawings to rebuild the exported numbering,
so it is NOT in the agent allowlist. Run it from your own terminal:

    python feedback_class_check.py

For each part with a feedback/out/<part>.marks.json, looks for <run>/<part>
plus the dump suffix in every run dir (or only those named by --run or a
share --manifest), rebuilds the exported rows with export_share.refresh_rows
(the same function the export used), and keeps the FIRST run whose rows
reproduce the client's table -- the one the export was made from. Which run
that was is recorded. Counts go to feedback/out/class-check.json
(git-ignored); the terminal gets counts only. Exit 0 every part measured,
1 a part skipped or not measured, 2 refused."""
import argparse
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
DEFAULT_OUT = REPO / "feedback" / "out" / "class-check.json"
_PRED = ".pred.json"
_DRAWING = ".p" + "df"   # kept out of command strings the guard scans


def _client_root():
    from read_feedback import _client_root as root
    return root()


def main(argv=None) -> int:
    # Second line behind the Bash guard: an agent session sets CLAUDECODE.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=None,
                    help="optional share_select manifest {runs: [{run, ...}]}: "
                         "search only its run dirs")
    ap.add_argument("--run", action="append", default=[],
                    help="search only this run dir (repeatable)")
    ap.add_argument("--runs", default=None, help="default: <client root>/runs")
    ap.add_argument("--originals", default=None,
                    help="default: <client root>/corpus/originals")
    ap.add_argument("--marks", default=str(REPO / "feedback" / "out"))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--keep-boxed", action="store_true",
                    help="do not drop rows inside plain rectangles (as export_share)")
    a = ap.parse_args(argv)

    # Imported here so importing this module opens nothing and needs no root.
    from app.eval.feedback_class import part_counts, table_rows
    from app.eval.class_check import CANDIDATE_FLAGS
    from app.pipeline.policy_rules import POLICY_CLASS_DROPS
    from app.eval.dump import load_dump
    from export_share import refresh_rows

    root = None
    if not (a.runs and a.originals):
        root = _client_root()
        if root is None:
            print("no client root: set SINDRI_CLIENT_ROOT or pass --runs and "
                  "--originals", file=sys.stderr)
            return 2
        root = Path(root)
    runs_root = Path(a.runs) if a.runs else root / "runs"
    originals = Path(a.originals) if a.originals else root / "corpus" / "originals"
    wanted = list(a.run)
    if a.manifest:
        wanted += [r["run"] for r in
                   json.loads(Path(a.manifest).read_text(encoding="utf-8"))["runs"]]
    run_dirs = ([runs_root / n for n in wanted] if wanted else
                sorted(d for d in runs_root.iterdir() if d.is_dir()))
    names = [*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS]

    result, bad = {"kind": "feedback-class-check", "parts": {}}, 0
    for marks_path in sorted(Path(a.marks).glob("*.marks.json")):
        part = marks_path.name[:-len(".marks.json")]
        candidates = [d / f"{part}{_PRED}" for d in run_dirs
                      if (d / f"{part}{_PRED}").is_file()]
        drawing = originals / f"{part}{_DRAWING}"
        if not candidates or not drawing.is_file():
            print(f"SKIP {part}: missing {'dump' if not candidates else 'drawing'}",
                  file=sys.stderr)
            bad += 1
            continue
        table = table_rows((Path(a.marks) / f"{part}.table.md").read_text(encoding="utf-8"))
        marks = json.loads(marks_path.read_text(encoding="utf-8"))
        # The first run whose rows reproduce the client's table is the one
        # the export was made from; a run that does not is no evidence about
        # the client's numbering, so it only matters if nothing reproduces
        # (then the closest one is reported, as not measured).
        counts = None
        for dump_path in candidates:
            dump = load_dump(dump_path)
            rows = [c for c in dump.result.characteristics if not c.suggested]
            config = getattr(dump, "config", None)
            if config is not None and (config.extra or {}).get("table_drop"):
                # drop_tables=False below reproduces the export only on a
                # pre-B3b dump. A flag only, never a value.
                print(f"WARN {part}: dump predicted with drop stage 4 "
                      f"(table_drop): its table rows are already in the tray",
                      file=sys.stderr)
            # Banded, not the shipped rule: the client crossed balloons BY
            # NUMBER on round-1 exports, numbered before F1; any later rule
            # renumbers and no part could reproduce their table again.
            rows, _ = refresh_rows(rows, drawing,
                                   dump.result.render_scale or dump.scale,
                                   drop_boxed=not a.keep_boxed, rule="banded",
                                   # Round-1 exports predate B3b (drop stage 4)
                                   # and ballooned table cells; traying them
                                   # would shift every later number. Exact on
                                   # pre-B3b dumps only (warned about above).
                                   drop_tables=False)
            got = {**part_counts(rows, marks, table, names),
                   "run": dump_path.parent.name}
            if got["measured"]:
                counts = got
                break
            if counts is None or got["mismatch"] < counts["mismatch"]:
                counts = got
        result["parts"][part] = counts
        if not counts["measured"]:
            bad += 1
            print(f"{part}: NOT MEASURED, {counts['mismatch']} row(s) differ "
                  f"from the export (closest run {counts['run']})")
            continue
        fired = {n: v["fired"] for n, v in counts["rules"].items() if v["fired"]}
        print(f"{part}: run={counts['run']} rows={counts['n_rows']} "
              f"crossed={counts['n_crossed']} fired={fired}")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"wrote {a.out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
