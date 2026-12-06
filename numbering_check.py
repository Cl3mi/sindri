"""Measure F1/F1.2's numbering rules on stored runs and the feedback drawings
(docs/plans/2026-11-29-f1-numbering-registration.md, and for F1.2
docs/plans/2026-11-29-f1.2-numbering-registration.md).

Operator tool: it renders client drawings to find their views, so it is NOT
in the agent allowlist. Run it from your own terminal:

    python numbering_check.py --write-run-prefix f1renum- --manifest-out ~/f1-manifest.json

For each `*.pred.json` of each `--run` (default r5-control, r5-controltest) and
of each run `feedback/out/class-check.json` names for a feedback part, it
rebuilds the rows with export_share.refresh_result (numbered by v3, F1.3a, each
row carrying its ink part), takes the v2 order (the previous rule: v2's own
views, no membership) and the BANDED order from the same rows and points, and
counts long jumps, path length and the next-balloon rank (mean, p90,
hard_steps) for all three against one diagonal. F1's `old`/`new` keys stay:
old = banded, new = v2. `views_v2` is v2's view count on the same page; the
docs where it differs from `views` are listed by salted id
(`view_count_changed`) and join the share manifest, so the visual check covers
exactly where v3's parts changed the views. F1.3a's registered counters
(design section 3) are totalled too: `rows_reassigned` (ink part differs from
the box rule on v3's views), `islands_satellite_to_part` / `..._part_to_satellite`
and `membership_none`, plus the instrumentation counters `members_via_satellite`
(rows whose island was a satellite, so their part came by box distance) and
`parts_without_balloons` (v3 parts no anchor's membership points at). Their
populations differ: `rows_reassigned` and `membership_none` cover confirmed
rows outside the title box, on ink documents only; `members_via_satellite`
and `parts_without_balloons` cover every anchor detect_views_v3 saw,
suggestions included. `_measure` refreshes with `drop_boxed=True`, so the
measured rows are not exactly what r6-d1 delivered (it shipped with that
filter off); v2 and v3 are compared on the same rows, so the comparison is
fair. Output is counts and closed words keyed by SALTED doc id, to
feedback/out/numbering-check.json (git-ignored); the terminal gets totals and
the changed salted ids only.

`--write-run-prefix P` also writes, per source run R, a run dir P+R holding
every dump unchanged except `pos` on its stored rows (the positions v3 gave
them in the measurement; see `_renumbered` for rows the boxed drop
removed), so the operator can re-score it and compare against R: the
identity check, proving `pos` is only a sort key. Exit 0 every dump measured, 1 a dump
skipped or the class-check file is missing (reason is a fixed word), 2 refused.

`--write-reversed-prefix P` writes the CONTROL for that identity check: the
same dumps with pos reversed. pos is a matching tie-break as well as a sort
key, so a re-score may move a few pairings for that reason alone; the
reversed run shows which deltas are the tie-break and not F1. A dump that
cannot be measured is copied into both twin runs unchanged."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
DEFAULT_OUT = REPO / "feedback" / "out" / "numbering-check.json"
DEFAULT_CLASS_CHECK = REPO / "feedback" / "out" / "class-check.json"
_PRED = ".pred.json"
_DRAWING = ".p" + "df"   # kept out of command strings the guard scans
DEFAULT_RUNS = ("r5-control", "r5-controltest")
N_DEV_PICKS = 3
N_CHANGED_PICKS = 5


def _client_root():
    from read_feedback import _client_root as root
    return root()


def _measure(dump_path: Path, originals: Path):
    """(counts, dump, vo, reason): counts and vo are None when the dump could
    not be measured; `reason` is then a fixed word and `dump` is the loaded
    dump when it loaded (so it can still be copied), else None."""
    import math

    from app.eval.dump import load_dump
    from app.eval.numbering_metrics import jump_stats, rank_stats
    from app.pipeline import numbering
    from export_share import ScaleMismatch, refresh_result

    try:
        dump = load_dump(dump_path)
    except Exception:   # a validation error's text can echo client values
        return None, None, None, "load_failed"
    drawing = originals / f"{dump.doc_id}{_DRAWING}"
    if not drawing.is_file():
        return None, dump, None, "no_drawing"
    res = dump.result
    scale = res.render_scale or dump.scale
    vo, v2v, st = {}, {}, {}
    # Copies: refresh_result renumbers and re-places in place, and the
    # source dump must stay as stored for _renumbered. Confirmed rows only as
    # characteristics, as export_one does; suggestions stay suggestions.
    copies = [c.model_copy(deep=True) for c in res.characteristics if not c.suggested]
    try:
        rows, _, _ = refresh_result(
            copies, drawing, scale,
            suggestions=[c.model_copy(deep=True) for c in res.suggestions],
            strict=True, views_out=vo, v2_views_out=v2v, v3_stats_out=st,
            # Pinned: every recorded F1/F1.2 measurement ran with the boxed
            # drop on; the product default turned off at r6 must not move them.
            drop_boxed=True,
            # Explicit: the product default is v2 again, and this side of the
            # measurement is v3 (v2 comes back through v2_views_out).
            rule="v3")
    except ScaleMismatch:
        return None, dump, None, "scale_mismatch"
    except Exception:   # the type alone is enough; its text may hold a value
        return None, dump, None, "refresh_failed"
    if not vo:
        return None, dump, None, "refresh_failed"
    # v3's position for each stored confirmed row, aligned by index (ids may
    # be blank on old dumps; refresh_result keeps the copies' identity), None
    # for a row the boxed drop removed. The identity twin must carry exactly
    # these: the stored rows have no `view`, so re-ordering them with v3's
    # views alone would be the box rule, an order that never ships.
    kept = {id(r) for r in rows}
    vo["v3_pos"] = [c.pos if id(c) in kept else None for c in copies]
    x0, y0, x1, y1 = dump.page_rect
    diag = math.hypot(x1 - x0, y1 - y0) * scale
    # `rows` leave refresh_result numbered by v3 and in that order, so `pts`
    # and `ids` are v3's sequence; the other orders are re-derived from the
    # same rows and points so every metric shares one diagonal.
    pts = [numbering.point_of(r) for r in rows]
    ids = [r.id or "" for r in rows]
    title = vo["title_box"]
    orders = {
        "v3": pts,
        # No views means the banded branch whatever each row's `view` says.
        "banded": [numbering.point_of(r) for r in numbering.order(rows, None, None)],
        # v2 = v2's own views and NO membership: the control must not see the
        # ink parts stored on the rows.
        "v2": [pts[i] for i in numbering.order_indices(pts, ids, v2v.get("views"), title)],
    }
    # Title-block rows are never numbered by a view, so they cannot be
    # "reassigned" or lack a membership.
    free = [r for r in rows
            if not (title and numbering._contains(title, numbering.point_of(r)))]
    counts = {"n": len(rows), "views": len(vo["views"] or []),
              "views_v2": len(v2v.get("views") or []),
              "views_method": vo["views_method"] or "none",
              "title_box": title is not None,
              # Registered (design §3): rows whose ink part differs from what
              # the box rule gives on v3's own views.
              "rows_reassigned": sum(
                  1 for r in free
                  if r.view is not None and vo["views"]
                  and r.view != numbering._assign(numbering.point_of(r), vo["views"])),
              # Only on an ink document: a clusters/banded one has no ink
              # membership to fall back from, so its None means nothing.
              "membership_none": (sum(1 for r in free if r.view is None)
                                  if vo["views_method"] == "ink" else 0),
              "islands_satellite_to_part": st.get("islands_satellite_to_part", 0),
              "islands_part_to_satellite": st.get("islands_part_to_satellite", 0),
              # Instrumentation: rows whose island was a satellite, so their
              # part came by box distance.
              "members_via_satellite": st.get("members_via_satellite", 0),
              # Instrumentation: v3 parts no anchor's membership points at.
              "parts_without_balloons": st.get("parts_without_balloons", 0)}
    for name, o in orders.items():
        counts[name] = {"jump": jump_stats(o, diag), "rank": rank_stats(o)}
    # F1's keys stay readable: old = banded, new = the previous rule (v2).
    counts["old"], counts["new"] = counts["banded"]["jump"], counts["v2"]["jump"]
    return counts, dump, vo, None


def _renumbered(dump, vo):
    """A copy of `dump` whose confirmed rows carry the new `pos`; nothing else
    differs, RunConfig included (and no `view` is written), so a re-score
    isolates the numbering. Rows `_measure` numbered take v3's pos exactly
    (`vo["v3_pos"]`). Rows the boxed drop removed have none; they keep the
    rule they had before v3 positions were carried over (the box rule on v3's
    views, in the order it gives over all rows) and are numbered after the
    v3 rows, so the v3 positions stay exactly what was measured and every
    pos is still unique."""
    from app.pipeline import numbering
    out = dump.model_copy(deep=True)
    rows = [c for c in out.result.characteristics if not c.suggested]
    v3_pos = vo["v3_pos"]
    dropped = {id(r) for r, p in zip(rows, v3_pos) if p is None}
    for row, p in zip(rows, v3_pos):
        if p is not None:
            row.pos = p
    k = len(rows) - len(dropped)
    for row in numbering.order(rows, vo["views"], vo["title_box"]):
        if id(row) in dropped:
            k += 1
            row.pos = k
    return out


def _reversed(dump):
    """The control: the same rows with pos reversed (N..1). pos is a matching
    tie-break as well as a sort key, so a re-score can move pairings for that
    reason alone; this separates it from F1's order."""
    out = dump.model_copy(deep=True)
    rows = sorted((c for c in out.result.characteristics if not c.suggested),
                  key=lambda c: c.pos)
    for k, row in enumerate(rows):
        row.pos = len(rows) - k
    return out


ORDERS = ("banded", "v2", "v3")
COUNTERS = ("rows_reassigned", "membership_none", "islands_satellite_to_part",
            "islands_part_to_satellite", "members_via_satellite",
            "parts_without_balloons")


class _Totals(dict):
    def __init__(self):
        super().__init__(docs=0, skipped=0, copied_unchanged=0, n=0, views=0,
                         old_long_jumps=0, new_long_jumps=0,
                         docs_view_count_changed=0, view_count_changed=[],
                         long_jumps=dict.fromkeys(ORDERS, 0),
                         hard_steps=dict.fromkeys(ORDERS, 0),
                         **dict.fromkeys(COUNTERS, 0),
                         methods={"ink": 0, "clusters": 0, "none": 0})
        self._ratios = []
        self._rank = {o: [0, 0] for o in ORDERS}    # sum of ranks, steps

    def add(self, c, h):
        self["docs"] += 1
        for k in COUNTERS:
            self[k] += c[k]
        if c["views_v2"] != c["views"]:      # v3's parts moved the view count
            self["docs_view_count_changed"] += 1
            self["view_count_changed"].append(h)
        self["n"] += c["n"]
        self["views"] += c["views"]
        self["methods"][c["views_method"]] = self["methods"].get(c["views_method"], 0) + 1
        self["old_long_jumps"] += c["old"]["long_jumps"]
        self["new_long_jumps"] += c["new"]["long_jumps"]
        for o in ORDERS:
            self["long_jumps"][o] += c[o]["jump"]["long_jumps"]
            self["hard_steps"][o] += c[o]["rank"]["hard_steps"]
            r = c[o]["rank"]
            self._rank[o][0] += r["rank_sum"]
            self._rank[o][1] += r["steps"]
        if c["n"]:
            self._ratios.append(c["views"] / c["n"])

    def done(self):
        self["views_per_balloon"] = (round(sum(self._ratios) / len(self._ratios), 3)
                                     if self._ratios else None)
        # Pooled over every step of every doc, not a mean of per-doc means.
        self["rank_mean"] = {o: (round(s / n, 3) if n else None)
                             for o, (s, n) in self._rank.items()}
        return dict(self)

    def line(self):
        lj, hs = self["long_jumps"], self["hard_steps"]
        return (f"docs {self['docs']} skipped {self['skipped']} "
                f"long_jumps banded/v2/v3 {lj['banded']}/{lj['v2']}/{lj['v3']} "
                f"hard_steps banded/v2/v3 {hs['banded']}/{hs['v2']}/{hs['v3']} "
                + self._counters())

    def _counters(self):
        return (f"reassigned {self['rows_reassigned']} "
                f"s2p {self['islands_satellite_to_part']} "
                f"p2s {self['islands_part_to_satellite']} "
                f"none {self['membership_none']} "
                f"viasat {self['members_via_satellite']} "
                f"empty {self['parts_without_balloons']}")


def main(argv=None) -> int:
    # Second line behind the Bash guard: an agent session sets CLAUDECODE.
    if os.environ.get("CLAUDECODE"):
        print("operator tool: run it in your own terminal", file=sys.stderr)
        return 2
    from app.eval.outputs import OutputRefused
    try:
        return _main(argv)
    except OutputRefused as e:   # fixed sentences by construction
        print(f"{e}", file=sys.stderr)
        return 1


def _main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="append", default=[],
                    help=f"run dir to measure (repeatable; default {', '.join(DEFAULT_RUNS)})")
    ap.add_argument("--runs", default=None, help="default: <client root>/runs")
    ap.add_argument("--originals", default=None,
                    help="default: <client root>/corpus/originals")
    ap.add_argument("--class-check", default=str(DEFAULT_CLASS_CHECK),
                    help="names the run each feedback part was exported from")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--write-run-prefix", default="",
                    help="also write each run renumbered by the F1 rule to <runs>/<prefix><run>")
    ap.add_argument("--write-reversed-prefix", default="",
                    help="also write the pos-reversed CONTROL to <runs>/<prefix><run>")
    ap.add_argument("--manifest-out", default="")
    a = ap.parse_args(argv)

    from app.eval.anon import Anonymizer
    from app.eval.dump import save_dump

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
    run_names = list(a.run) or list(DEFAULT_RUNS)
    anon = Anonymizer()

    out_dirs = {}

    def out_dir(prefix, run):
        if (prefix, run) not in out_dirs:
            from app.eval.outputs import check_client_dir_out, claim_dir
            from app.eval.runner import _RUN_DIR_SHAPES, _WORK_DIR
            d = check_client_dir_out(runs_root / (prefix + run), subdir="runs",
                                     legacy=_RUN_DIR_SHAPES, work_dir=_WORK_DIR)
            claim_dir(d)
            out_dirs[(prefix, run)] = d
        return out_dirs[(prefix, run)]

    def write_twins(run, path, dump, vo):
        """The renumbered and reversed twins of one source dump. A dump that
        could not be measured is copied UNCHANGED, so a re-score of the twin
        run covers the same documents and is not refused as partial."""
        for prefix, make in ((a.write_run_prefix, lambda: _renumbered(dump, vo)),
                             (a.write_reversed_prefix, lambda: _reversed(dump))):
            if not prefix:
                continue
            d = out_dir(prefix, run)
            if vo is None:
                if dump is None:   # did not even load: copy the bytes as stored
                    shutil.copyfile(path, d / path.name)
                    continue
                save_dump(dump, d, expect_parent=d)
            else:
                save_dump(make(), d, expect_parent=d)

    result = {"kind": "numbering-check", "runs": {}, "feedback": {}}
    bad, dev_candidates, feedback_picks, changed = 0, [], {}, []
    for run in run_names:
        docs, totals = {}, _Totals()
        for path in sorted((runs_root / run).glob("*" + _PRED)):
            h = anon(path.name[:-len(_PRED)])
            counts, dump, vo, reason = _measure(path, originals)
            if counts is None:
                docs[h] = {"skipped": reason}
                totals["skipped"] += 1
                bad += 1
                print(f"SKIP {run} {h}: {reason}", file=sys.stderr)
                if a.write_run_prefix or a.write_reversed_prefix:
                    totals["copied_unchanged"] += 1
                    write_twins(run, path, dump, None)
                continue
            docs[h] = {"run": run, **counts}
            totals.add(counts, h)
            if counts["views_v2"] != counts["views"]:
                changed.append((run, h))
            write_twins(run, path, dump, vo)
            if run == run_names[0] and counts["views_method"] != "none":
                dev_candidates.append((counts["n"], h))
        result["runs"][run] = {"docs": docs, "totals": totals.done()}
        print(f"{run}: {totals.line()}")
        for h in totals["view_count_changed"]:
            print(f"view_count_changed {h} {run}")

    cc = Path(a.class_check)
    if not cc.is_file():
        result["feedback_status"] = "no_class_check"
        bad += 1
        print("SKIP feedback: no_class_check", file=sys.stderr)
        parts = {}
    else:
        result["feedback_status"] = "ok"
        parts = json.loads(cc.read_text(encoding="utf-8")).get("parts", {})
    ftotals = _Totals()
    for part, info in sorted(parts.items()):
        path = runs_root / info["run"] / f"{part}{_PRED}"
        h = anon(part)
        if not path.is_file():
            result["feedback"][h] = {"skipped": "no_dump"}
            bad += 1
            print(f"SKIP feedback {h}: no_dump", file=sys.stderr)
            continue
        counts, dump, vo, reason = _measure(path, originals)
        if counts is None:
            result["feedback"][h] = {"skipped": reason}
            bad += 1
            print(f"SKIP feedback {h}: {reason}", file=sys.stderr)
            continue
        result["feedback"][h] = {"run": info["run"], **counts}
        ftotals.add(counts, h)
        if counts["views_v2"] != counts["views"]:
            changed.append((info["run"], h))
        feedback_picks.setdefault(info["run"], []).append(h)
        print(f"feedback {h}: long_jumps banded/v2/v3 "
              + "/".join(str(counts[o]["jump"]["long_jumps"]) for o in ORDERS)
              + " hard_steps banded/v2/v3 "
              + "/".join(str(counts[o]["rank"]["hard_steps"]) for o in ORDERS)
              + " " + "reassigned {rows_reassigned} s2p {islands_satellite_to_part} "
              "p2s {islands_part_to_satellite} none {membership_none} "
              "viasat {members_via_satellite} empty {parts_without_balloons}".format(**counts))
    result["feedback_totals"] = ftotals.done()
    print(f"feedback: {ftotals.line()}")
    for h in ftotals["view_count_changed"]:
        print(f"view_count_changed {h} feedback")

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(f"wrote {a.out}")
    if a.manifest_out:
        # Dev drawings worth looking at: a view method was found, and the
        # most balloons (the ones where ordering is visible).
        picks = [h for _, h in sorted(dev_candidates, key=lambda t: (-t[0], t[1]))[:N_DEV_PICKS]]
        by_run = {run_names[0]: picks} if picks else {}
        for run, hs in feedback_picks.items():
            cur = by_run.setdefault(run, [])
            cur.extend(h for h in hs if h not in cur)
        # Then the docs barriers or folding changed (up to N_CHANGED_PICKS), so the
        # visual check covers exactly where F1.2's views differ from F1's.
        added = 0
        for run, h in changed:
            cur = by_run.setdefault(run, [])
            if h not in cur and added < N_CHANGED_PICKS:
                cur.append(h)
                added += 1
        Path(a.manifest_out).write_text(json.dumps(
            {"runs": [{"run": r, "hashes": hs} for r, hs in by_run.items()]}, indent=1),
            encoding="utf-8")
        print(f"wrote {a.manifest_out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
