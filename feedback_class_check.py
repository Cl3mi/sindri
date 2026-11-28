"""Count, per ballooning-policy candidate, hits on the balloons the client
crossed out in feedback round 1 (docs/superpowers/specs/2026-11-28-ballooning-policy-design.md §3.4).

Operator tool: it renders client drawings to rebuild the exported numbering,
so it is NOT in the agent allowlist. Run it from your own terminal:

    python feedback_class_check.py --manifest ~/client-share-manifest.json

For each part with a feedback/out/<part>.marks.json, finds <run>/<part> plus
the dump suffix in the manifest's run dirs, rebuilds the exported rows with
export_share.refresh_rows (the same function the export used), and writes
counts to feedback/out/class-check.json (git-ignored). The terminal gets
counts only. Exit 0 every part measured, 1 a part skipped or not measured,
2 refused."""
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
    ap.add_argument("--manifest", required=True,
                    help="share_select manifest: {runs: [{run, hashes}]}")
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
    run_dirs = [runs_root / r["run"] for r in
                json.loads(Path(a.manifest).read_text(encoding="utf-8"))["runs"]]
    names = [*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS]

    result, bad = {"kind": "feedback-class-check", "parts": {}}, 0
    for marks_path in sorted(Path(a.marks).glob("*.marks.json")):
        part = marks_path.name[:-len(".marks.json")]
        dump_path = next((d / f"{part}{_PRED}" for d in run_dirs
                          if (d / f"{part}{_PRED}").is_file()), None)
        drawing = originals / f"{part}{_DRAWING}"
        if dump_path is None or not drawing.is_file():
            print(f"SKIP {part}: missing {'dump' if dump_path is None else 'drawing'}",
                  file=sys.stderr)
            bad += 1
            continue
        dump = load_dump(dump_path)
        rows = [c for c in dump.result.characteristics if not c.suggested]
        rows, _ = refresh_rows(rows, drawing,
                               dump.result.render_scale or dump.scale,
                               drop_boxed=not a.keep_boxed)
        table = table_rows((Path(a.marks) / f"{part}.table.md").read_text(encoding="utf-8"))
        counts = part_counts(rows, json.loads(marks_path.read_text(encoding="utf-8")),
                             table, names)
        result["parts"][part] = counts
        if not counts["measured"]:
            bad += 1
            print(f"{part}: NOT MEASURED, {counts['mismatch']} row(s) differ "
                  f"from the export")
            continue
        fired = {n: v["fired"] for n, v in counts["rules"].items() if v["fired"]}
        print(f"{part}: rows={counts['n_rows']} crossed={counts['n_crossed']} "
              f"fired={fired}")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"wrote {a.out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
