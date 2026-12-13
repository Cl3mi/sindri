"""Eval harness CLI.

    python -m app.eval.runner probe   eval_data/pdfs            # day-one: balloon encoding
    python -m app.eval.runner headers eval_data/excel           # day-one: Excel schema
    python -m app.eval.runner ingest  --pdfs ... --excel ... --out eval_data/gold
    python -m app.eval.runner split   --gold eval_data/gold --variants v.txt \
                                      --out docs/eval/splits.json
    python -m app.eval.runner predict --pdfs ... --out eval_data/runs/<name> \
                                      [--splits docs/eval/splits.json --split dev]
    python -m app.eval.runner score   --run eval_data/runs/<name> --gold ... \
                                      --name <name> --out <report.json> \
                                      [--splits ... --split dev] [--weights w.json]
    python -m app.eval.runner compare <report_a.json> <report_b.json> [--out c.json]

probe/headers/ingest/split/score/compare are CPU-only. predict imports the
model stack lazily and captures the RunConfig fingerprint at run time.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import fitz

from pydantic import ValidationError

from app.eval.anon import Anonymizer, SaltMissing, salt_is_persistent
from app.eval.errors import RunnerError
from app.eval.balloons import probe_pdf, shape_report
from app.eval.balloon_cv import cv_report
from app.eval.dump import load_dump, save_dump
from app.eval.excel_gold import dump_headers, sheet_vocabulary
from app.eval.ingest import build_gold_doc
from app.eval.outputs import (CLIENT_FILE_MODE, OutputRefused,
                              check_client_dir_out, check_client_file_out,
                              check_digest_out, claim_dir, prepare_parent,
                              write_atomic, write_json_digest)
from app.eval.models import (GoldDoc, MatchParams, PredictionDump,
                             ReviewCostWeights, RunConfig, RunReport)
from app.eval.report import aggregate, compare_runs, per_doc_rows, summarize
from app.eval.score import score_doc
from app.eval.splits import load_splits, make_splits, save_splits, splits_hash


_PDF_GLOB = "*.pdf"


def _git_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).parent, text=True).strip()
    except Exception:
        return "unknown"


def _prompt_sha256() -> str:
    try:
        from app.pipeline.ocr import vlm_backend as vb
        # The EFFECTIVE prompts, not the module constants: a variant selected by
        # environment variable has to move this hash, or two arms would be
        # indistinguishable in every report they produce. With no variant set
        # this is byte-identical to the old five-constant join.
        blob = "\n".join(vb.effective_prompts())
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
    except Exception:
        return "unavailable"


def _select_docs(doc_ids, splits_path, split_name):
    if not splits_path:
        return sorted(doc_ids), "", "all"
    splits = load_splits(splits_path)
    keep = set(splits[split_name])
    return (sorted(d for d in doc_ids if d in keep),
            splits_hash(splits), split_name)


def _read_docs_file(path) -> list:
    """The ids a `predict --docs-file` lists, in file order, de-duplicated.

    One id per line; blank lines and `#` comments are the operator's notes.
    A read failure propagates as OSError/UnicodeDecodeError, which `main`
    reports by TYPE only: the file and its path name client part numbers."""
    ids = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line not in ids:
            ids.append(line)
    return ids


def predict_one(pdf_path, doc_id: str, dpi: int, backend,
                config: RunConfig, work_dir,
                detect_only: bool = False) -> PredictionDump:
    from app.pipeline.extract import extract
    result = extract(pdf_path, Path(work_dir) / doc_id, dpi=dpi,
                     backend=backend, detect_only=detect_only)
    doc = fitz.open(pdf_path)
    rect = doc[0].rect
    doc.close()
    # The render clamps its dpi to a pixel budget on large-format sheets, so the
    # scale that interprets these boxes is the render's, NOT dpi/72. Taking the
    # requested dpi here would corrupt every coordinate in the dump silently.
    return PredictionDump(doc_id=doc_id, config=config,
                          scale=result.render_scale,
                          page_rect=(rect.x0, rect.y0, rect.x1, rect.y1),
                          result=result)


def _anon(args, throwaway_ok: bool = False) -> Anonymizer:
    """Every human-readable line goes through this. Default ON: client part
    numbers must not reach an AI context (--show-ids is for a human terminal).

    Without a persistent salt this refuses (SaltMissing, caught in main) rather
    than mint one. Only `throwaway_ok` callers -- predict and verify, which run
    in the GPU container and warn about it -- take an in-memory salt."""
    enabled = not getattr(args, "show_ids", False)
    if enabled and throwaway_ok and not salt_is_persistent():
        return Anonymizer.ephemeral()
    return Anonymizer(enabled=enabled)


def _spread(values):
    import statistics
    vals = sorted(values)
    if not vals:
        return {"min": 0, "median": 0, "max": 0, "total": 0}
    return {"min": vals[0], "median": statistics.median(vals),
            "max": vals[-1], "total": sum(vals)}


def _probe_summary(records) -> dict:
    """Corpus-level view of the encoding question, so a 100-doc probe costs one
    object instead of 100 lines."""
    annot_types = {}
    for rec in records:
        for name, n in (rec.get("annot_types") or {}).items():
            annot_types[name] = annot_types.get(name, 0) + n
    # The scope policy's two exclusions, counted over the WHOLE corpus rather
    # than the 20 documents that have gold -- `score` can only count them where
    # it can score. A drawing can fail both tests, so the two exclusion counts
    # do not sum to `excluded_docs`; `supported + excluded == n_docs` is the
    # identity that holds, and it is the number the client asks for.
    clamp_known = [r for r in records if "render_clamped" in r]
    unmeasured = len(records) - len(clamp_known)
    supported = sum(1 for r in clamp_known
                    if not r["render_clamped"] and r.get("n_pages", 1) <= 1)
    scope = ({"supported_docs": supported,
              "excluded_docs": len(records) - supported} if not unmeasured
             else {})
    return {
        "n_docs": len(records),
        "multi_page_docs": sum(1 for r in records if r.get("n_pages", 1) > 1),
        "render_clamped_docs": sum(1 for r in clamp_known if r["render_clamped"]),
        # Never a plausible-looking 0: a probe record predating the clamp test
        # would otherwise be counted as "fits at full resolution", and
        # supported_docs is withheld entirely rather than guessed. The defect
        # DocScore.frame_origin_frac exists to prevent, in the other direction.
        "render_clamped_not_measured": unmeasured,
        **scope,
        "pages_per_doc": _spread(r.get("n_pages", 1) for r in records),
        "with_balloons": sum(1 for r in records if r["n_balloons"]),
        "with_annotations": sum(1 for r in records if r.get("n_annots")),
        "with_images": sum(1 for r in records if r["has_images"]),
        "without_vector_text": sum(1 for r in records if not r["n_words"]),
        "without_vector_content": sum(1 for r in records if not r["n_drawings"]),
        "with_duplicate_numbers": sum(1 for r in records
                                      if r.get("duplicate_numbers")),
        "with_numeric_annotations": sum(1 for r in records
                                        if r.get("n_annot_numbers")),
        "annot_types": annot_types,
        "balloons_per_doc": _spread(r["n_balloons"] for r in records),
        "annots_per_doc": _spread(r.get("n_annots", 0) for r in records),
        "numeric_annots_per_doc": _spread(r.get("n_annot_numbers", 0)
                                          for r in records),
        "vector_items_per_doc": _spread(r["n_drawings"] for r in records),
        "circles_per_doc": _spread(r["n_circles"] for r in records),
        "words_per_doc": _spread(r["n_words"] for r in records),
    }


def _shapes_summary(records) -> dict:
    """Calibration view: why balloon recovery does or does not fire."""
    kinds, widths = {}, {}
    for rec in records:
        for k, n in rec["item_kinds"].items():
            kinds[k] = kinds.get(k, 0) + n
        for k, n in rec["shape_widths"].items():
            widths[k] = widths.get(k, 0) + n
    return {
        "n_docs": len(records),
        "docs_with_digit_words": sum(1 for r in records if r["digit_words"]),
        "digit_words_per_doc": _spread(r["digit_words"] for r in records),
        "digit_words_in_shape_per_doc": _spread(r["digit_words_in_shape"]
                                                for r in records),
        "near_square_shapes_per_doc": _spread(r["near_square_shapes"]
                                              for r in records),
        "digit_height_median": _spread(r["digit_height_median"]
                                       for r in records),
        "item_kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
        "shape_widths": dict(sorted(widths.items(), key=lambda kv: -kv[1])),
    }


def _cmd_probe(args):
    anon = _anon(args)
    records = []
    if args.cv_report:
        reps = [cv_report(f, dpi=150)
                for f in sorted(Path(args.dir).glob("*.p" + "df"))]
        agg, sizes = {}, {}
        keys = ("coloured_px", "dark_px", "blue_px_m15", "blue_px_m40",
                "blue_px_m80", "n_contours", "n_candidates", "n_read")
        for k in keys:
            agg[k] = _spread(r.get(k, 0) for r in reps)
        for r in reps:
            for b, n in (r.get("contour_sizes_pt") or {}).items():
                sizes[b] = sizes.get(b, 0) + n
        print(json.dumps({"n_docs": len(reps),
                          "docs_with_blue": sum(1 for r in reps
                                                if r.get("blue_px_m40", 0) > 0),
                          "docs_with_candidates": sum(1 for r in reps
                                                      if r.get("n_candidates")),
                          "docs_with_readings": sum(1 for r in reps
                                                    if r.get("n_read")),
                          **agg, "contour_sizes_pt": sizes},
                         indent=1, ensure_ascii=False))
        return 0
    if args.shapes:
        reps = [shape_report(f) for f in sorted(Path(args.dir).glob(_PDF_GLOB))]
        print(json.dumps(_shapes_summary(reps), indent=1, ensure_ascii=False))
        return 0
    for pdf in sorted(Path(args.dir).glob(_PDF_GLOB)):
        rec = probe_pdf(pdf)
        rec.pop("pdf", None)
        records.append(rec)
        if not args.summary:
            print(json.dumps({"doc": anon(pdf.stem), **rec}, ensure_ascii=False))
    if args.summary:
        print(json.dumps(_probe_summary(records), indent=1, ensure_ascii=False))
    return 0


# Structural traits that mark a drawing as atypical for this corpus. Forcing
# these into the frozen test split is what makes cross-template generalization
# visible (handoff section 6) — and it is derivable, so no human labels anything.
def _atypical_traits(rec) -> list:
    traits = []
    if rec.get("n_pages", 1) > 1:
        traits.append("multi_page")
    if not rec.get("n_words"):
        traits.append("no_text_layer")
    if not rec.get("n_drawings"):
        traits.append("no_vector_content")
    if rec.get("has_images"):
        traits.append("raster_content")
    if rec.get("n_annots"):
        traits.append("annotated")
    return traits


def _cmd_variants(args):
    # Part numbers, and the split is built from them: directly under
    # <root>/meta/, never overwriting an existing list.
    out = check_client_file_out(args.out, subdir="meta", suffix=".txt",
                                avoid=_inputs(args, "pdfs"))
    anon = _anon(args)
    scored, trait_counts = [], {}
    for pdf in sorted(Path(args.dir if hasattr(args, "dir") else args.pdfs)
                      .glob(_PDF_GLOB)):
        rec = probe_pdf(pdf)
        traits = _atypical_traits(rec)
        for t in traits:
            trait_counts[t] = trait_counts.get(t, 0) + 1
        if traits:
            scored.append((len(traits), pdf.stem, traits))
    # most atypical first; doc id breaks ties so the choice is reproducible
    scored.sort(key=lambda t: (-t[0], t[1]))
    limit = args.limit if args.limit is not None else max(1, len(scored))
    chosen = scored[:limit]

    _write_checked(out, "\n".join(stem for _, stem, _ in chosen) + "\n",
                   CLIENT_FILE_MODE)

    n_docs = len(list(Path(args.pdfs).glob(_PDF_GLOB)))
    print(json.dumps({
        "n_docs": n_docs,
        "n_atypical": len(scored),
        "n_variants": len(chosen),
        "trait_counts": dict(sorted(trait_counts.items(), key=lambda kv: -kv[1])),
        "variants": [{"doc": anon(stem), "traits": traits}
                     for _, stem, traits in chosen],
        "written_to": str(out),
    }, indent=1, ensure_ascii=False))
    return 0


def _headers_summary(records) -> dict:
    """Group sheets by their header signature: the answer to 'how many distinct
    layouts are in this corpus' in one object instead of one line per file."""
    schemas, header_rows, unmapped = {}, {}, {}
    ok = [r for r in records if "error" not in r]
    for rec in ok:
        key = tuple(rec.get("headers", []))
        schemas[key] = schemas.get(key, 0) + 1
        row = str(rec.get("header_row"))
        header_rows[row] = header_rows.get(row, 0) + 1
        for field in ("pos", "char_type", "nominal", "upper_tol", "lower_tol"):
            if field not in rec.get("mapped_fields", []):
                unmapped[field] = unmapped.get(field, 0) + 1
    ranked = sorted(schemas.items(), key=lambda kv: -kv[1])
    # why failures fail: which sheet names exist, and where a pos-header sits
    sheet_names, deep_hits = {}, {}
    for rec in records:
        for name in rec.get("sheet_names", []):
            sheet_names[name] = sheet_names.get(name, 0) + 1
        for entry in rec.get("scan", []):
            if entry.get("pos_row") is not None:
                key = f"{entry['sheet']}@row{entry['pos_row']}"
                deep_hits[key] = deep_hits.get(key, 0) + 1
    return {
        "n_docs": len(records),
        "with_error": sum(1 for r in records if "error" in r),
        "sheet_names": dict(sorted(sheet_names.items(), key=lambda kv: -kv[1])),
        "pos_header_found_at": dict(sorted(deep_hits.items(),
                                           key=lambda kv: -kv[1])),
        "with_duplicate_pos": sum(1 for r in ok if r.get("duplicate_pos")),
        "header_rows": header_rows,
        "unmapped_fields": unmapped,
        "rows_per_doc": _spread(r.get("n_rows", 0) for r in ok),
        "schemas": [{"docs": n, "headers": list(k)} for k, n in ranked],
    }


def _cmd_headers(args):
    anon = _anon(args)
    records, vocab_freq = [], {}
    for xlsx in sorted(Path(args.dir).glob("*.xlsx")):
        info = dump_headers(xlsx)
        info.pop("file", None)
        records.append(info)
        if args.summary and args.captions:
            for text in sheet_vocabulary(xlsx):
                vocab_freq[text] = vocab_freq.get(text, 0) + 1
        if not args.summary:
            print(json.dumps({"doc": anon(xlsx.stem), **info}, ensure_ascii=False))
    if args.summary:
        digest = _headers_summary(records)
        # captions shared by many workbooks; a per-part value cannot repeat here
        if args.captions:
            shared = {t: n for t, n in vocab_freq.items() if n >= args.min_docs}
            digest["shared_captions"] = dict(
                sorted(shared.items(), key=lambda kv: -kv[1])[:60])
        print(json.dumps(digest, indent=1, ensure_ascii=False))
    return 0


# What a class-C directory written before H1 holds, by tool: such a dir
# carries no .sindri-output marker but is still ours (predict resume on the
# GPU host depends on it). Top-level names only.
_GOLD_DIR_SHAPES = ("*.gold.json", "doc_id_map.json")
_RUN_DIR_SHAPES = ("*.pred.json", ".complete")
# predict/verify render into <out>/_work/<doc>/ and never remove it.
_WORK_DIR = "_work"


def _cmd_ingest(args):
    # Checked and claimed before anything is read: gold holds client values,
    # so the dir is <root>/gold itself or a direct child of it, and it is
    # absent, empty, ours, or a pre-H1 ingest.
    out = check_client_dir_out(
        args.out, subdir="gold", legacy=_GOLD_DIR_SHAPES, subdir_itself=True,
        avoid=_inputs(args, "pdfs", "excel", "originals", "variants"))
    pdfs = {p.stem: p for p in Path(args.pdfs).glob(_PDF_GLOB)}
    excels = {p.stem: p for p in Path(args.excel).glob("*.xlsx")}
    if not set(pdfs) & set(excels):
        # Before anything is written: an empty ingest would otherwise stamp
        # the directory and rewrite doc_id_map.json as {}, erasing the
        # hash-to-drawing trace of a populated gold dir. (Re-ingesting a
        # REAL corpus over a populated dir stays allowed -- the operator's
        # call, not a flag here.)
        print("ERROR: no drawing/sheet pair found in --pdfs and --excel; "
              "nothing was written", file=sys.stderr)
        return 1
    claim_dir(out)
    variants = set(Path(args.variants).read_text().split()) if args.variants else set()
    anon = _anon(args)
    unpaired = sorted(set(pdfs) ^ set(excels))
    if unpaired:
        print(f"WARNING: unpaired stems (skipped): {[anon(s) for s in unpaired]}",
              file=sys.stderr)
    low_join, provenance = [], []
    paired = sorted(set(pdfs) & set(excels))
    originals = ({p.stem: p for p in Path(args.originals).glob(_PDF_GLOB)}
                 if getattr(args, "originals", None) else {})
    if originals:
        no_original = sorted(set(paired) - set(originals))
        if no_original:
            # Loud, because these documents lose their geometry entirely: keeping
            # stamped-space coordinates would reinstate the fault --originals
            # exists to remove, so the positions are dropped and the rows fall
            # back to value matching.
            print(f"WARNING: no original for (positions dropped, rows matched on "
                  f"value and counted as unlocated): {[anon(s) for s in no_original]}",
                  file=sys.stderr)
    for stem in paired:
        gold = build_gold_doc(pdfs[stem], excels[stem], doc_id=stem,
                              is_variant=stem in variants, use_cv=args.cv,
                              target_pdf=originals.get(stem),
                              require_target=bool(originals))
        write_atomic(out / f"{stem}.gold.json", gold.model_dump_json(indent=1),
                     mode=CLIENT_FILE_MODE, expect_parent=out)
        provenance.append(gold.provenance)
        if gold.provenance["join_rate"] < 0.95:
            low_join.append((anon(stem), gold.provenance["join_rate"]))
    # Local-only trace file so a human can map a hash back to a drawing. Never
    # committed (gitignored + blocked by .git/hooks/pre-commit).
    write_atomic(out / "doc_id_map.json",
                 json.dumps(anon.mapping(paired), indent=1),
                 mode=CLIENT_FILE_MODE, expect_parent=out)
    if args.summary:
        print(json.dumps(_ingest_summary(provenance), indent=1,
                         ensure_ascii=False))
        return 0
    if low_join:
        print(f"ATTENTION: join_rate < 0.95 (inspect manually): {low_join}",
              file=sys.stderr)
    print(f"ingested {len(paired)} docs -> {out}")
    return 0


def _merge_counts(dicts) -> dict:
    out = {}
    for d in dicts:
        for k, n in (d or {}).items():
            out[k] = out.get(k, 0) + n
    return dict(sorted(out.items(), key=lambda kv: -kv[1])[:25])


def _ingest_summary(provenance) -> dict:
    """Where the join actually stands: balloons recovered from the drawings
    versus rows in the sheets, and which side each shortfall is on. pdf_only
    means a recovered number the sheet does not list (over-detection);
    excel_only means a listed characteristic no balloon was found for."""
    return {
        "n_docs": len(provenance),
        "docs_fully_joined": sum(1 for p in provenance
                                 if p["join_rate"] >= 0.999),
        "join_rate": _spread(round(p["join_rate"], 4) for p in provenance),
        "balloons_total": sum(p["n_balloons"] for p in provenance),
        "excel_rows_total": sum(p["n_excel_rows"] for p in provenance),
        "pdf_only_total": sum(len(p["pdf_only"]) for p in provenance),
        "excel_only_total": sum(len(p["excel_only"]) for p in provenance),
        "without_position_total": sum(p.get("without_position", 0)
                                      for p in provenance),
        "on_later_pages_total": sum(p.get("on_later_pages", 0)
                                    for p in provenance),
        "recovered_by_cv_total": sum(p.get("recovered_by_cv", 0)
                                     for p in provenance),
        "unlocated_kinds": _merge_counts(p.get("unlocated_kinds", {})
                                         for p in provenance),
        "gold_kinds": _merge_counts(p.get("kinds", {}) for p in provenance),
        "unlocated_char_types": _merge_counts(
            p.get("unlocated_char_types", {}) for p in provenance),
        "balloons_per_doc": _spread(p["n_balloons"] for p in provenance),
        "excel_rows_per_doc": _spread(p["n_excel_rows"] for p in provenance),
        "pdf_only_per_doc": _spread(len(p["pdf_only"]) for p in provenance),
        "excel_only_per_doc": _spread(len(p["excel_only"]) for p in provenance),
        "docs_with_duplicate_balloons": sum(
            1 for p in provenance if p.get("duplicate_balloons")),
    }


def _load_gold_dir(gold_dir):
    return {g.doc_id: g for g in
            (GoldDoc.model_validate_json(p.read_text(encoding="utf-8"))
             for p in sorted(Path(gold_dir).glob("*.gold.json")))}


def _cmd_split(args):
    # The split is FROZEN (6d174d5e4f1b9228) and lists part numbers: it goes
    # only directly under <root>/meta/, and kind=None means an existing file
    # is never replaced -- re-splitting is a deliberate act of moving it.
    target = check_client_file_out(args.out, subdir="meta", suffix=".json",
                                   avoid=_inputs(args, "gold"))
    gold = _load_gold_dir(args.gold)
    variants = [d for d, g in gold.items() if g.is_variant]
    splits = make_splits(sorted(gold), variants, seed=args.seed)
    path = save_splits(splits, target, expect_parent=target.parent)
    # The hash is the committable proof that a split is frozen: every report
    # embeds it, and compare refuses runs whose splits differ. The file itself
    # lists part numbers and stays outside the repo.
    print(json.dumps({
        "written_to": str(path),
        "splits_hash": splits_hash(splits),
        "seed": splits["seed"],
        "train": len(splits["train"]),
        "dev": len(splits["dev"]),
        "test": len(splits["test"]),
        "variants": len(splits["variants"]),
        "variants_all_in_test": set(splits["variants"]) <= set(splits["test"]),
    }, indent=1))
    return 0


def _reusable_dump(path: Path, config: RunConfig):
    """An already-written dump, but only if THIS config produced it.

    Resume exists so a 20-document run survives an interruption without paying
    for the documents it already finished. It must not become a way to blend two
    pipelines into one run: `score` refuses to mix configs, and a dump written
    before a code change is not the same measurement. An unreadable dump is
    treated as absent and simply re-predicted."""
    if not path.exists():
        return None
    try:
        dump = load_dump(path)
    except Exception:
        return None
    return dump if dump.config == config else None


def _predict_extra(detect_only: bool = False) -> dict:
    """Everything RunConfig.extra must carry for a dump to be identifiable.

    A function rather than an expression inside _cmd_predict so it can be
    tested without loading a checkpoint. Every key here exists because two runs
    were once indistinguishable without it, and _reusable_dump compares the
    WHOLE RunConfig: a missing key does not merely lose information, it makes a
    re-run skip documents as "already predicted" across the change being
    measured.
    """
    from app.pipeline.detect import active_knobs
    from app.pipeline.extract import active_crop_knobs
    from app.pipeline.numbering import NUMBERING
    from app.pipeline.ring import PLACEMENT
    from app.pipeline.ocr.hybrid_backend import active_hybrid_config
    from app.pipeline.ocr.vlm_backend import (active_adapter,
                                              active_adapter_scope,
                                              active_prompts, active_quant)
    from app.pipeline.review import active_review_policy
    # extra carries the detection knobs actually in effect. Without them two
    # experiment arms yield indistinguishable reports, and _reusable_dump —
    # which compares the whole RunConfig — would skip a document as "already
    # predicted" after a knob change. git_sha is always "unknown" in the
    # container (.git is dockerignored), so this is the only thing that tells
    # one arm's dumps from another's.
    return {**active_knobs(), **active_prompts(),
            # Which numbering order the dumps carry (F1). pos is only a key in
            # scoring, but a dump must still say which order its numbers follow.
            "numbering": NUMBERING,
            # Where the bubbles sit (F3). Bubble positions feed the placement
            # metrics, so a dump must say which rule drew them.
            "placement": PLACEMENT,
            # The needs-review threshold. Pipeline behaviour, not scoring
            # policy, so it is baked into the dumps and nothing downstream can
            # recover it -- and two runs either side of a change to it are
            # otherwise indistinguishable in every field above.
            **active_review_policy(),
            # model_id cannot express HOW the weights were loaded, and Rung
            # 3's control differs from its arm only in whether an adapter is
            # attached. Without these two the runs would be indistinguishable
            # in every report they produce.
            **({"quant": active_quant()} if active_quant() else {}),
            # Which serving stack produced these dumps. Only recorded when
            # it is not the transformers path, so every historical dump keeps
            # the config it already has and stays reusable.
            **({"serving_backend": _serving_backend()}
               if _serving_backend() else {}),
            **({"adapter": active_adapter(),
                # Which pass the adapter is served over. r3-lora72bnf4 served
                # it over the whole model and the scoped arm serves it over
                # the read pass; they agree in every other field here, so
                # without this the void arm's dumps and the real one's are
                # indistinguishable and _reusable_dump could skip a document
                # as "already predicted" across the change being measured.
                "adapter_scope": active_adapter_scope()}
               if active_adapter() else {}),
            # What crop the reader was handed. r3-hybrid measured this as the
            # dominant term in read accuracy (-0.206 for the boxes against
            # +0.013 for the reader), and it is absent on every dump before
            # 2026-09-14 -- which means "the defaults", not "unknown".
            **active_crop_knobs(),
            # Which weights LOCALISED. model_id names the read model,
            # because that is where the values come from, so on a hybrid run it
            # is the only record of the variable the arm is about.
            **active_hybrid_config(),
            # A boxes-only dump carries no values and must never be scored.
            # Recording it here is what stops a resume, a compare, or a human
            # from mistaking one for a full run.
            **({"detect_only": True} if detect_only else {})}


def warn_if_throwaway_ids(args) -> None:
    """predict and verify both run in the GPU container, which has no salt:
    their hashed ids join to nothing, and without this line their logs read
    as authoritative. One helper so the two commands cannot drift apart."""
    if not getattr(args, "show_ids", False) and not salt_is_persistent():
        print("WARNING: no persistent doc-id salt (SINDRI_DOC_SALT unset, "
              "~/.claude/sindri-doc-salt absent) — the hashed ids below are "
              "throwaway and cannot be joined to a locally-scored report. "
              "Read per-document facts from `runner summary` instead.",
              file=sys.stderr)


def _cmd_verify(args):
    from app.eval.verify import cmd_verify
    return cmd_verify(args)


def _cmd_predict(args):
    import os
    docs_file = getattr(args, "docs_file", None)
    # A hand-picked preview set (--docs-file) and a split are two different
    # contracts for "which documents this run covers". Given together, one
    # would be silently ignored, so both refuse before anything is claimed.
    if docs_file and (args.splits or args.split is not None):
        raise RunnerError("--docs-file cannot be combined with --splits/--split")
    # Read before the dir is claimed or the backend loads: a missing file on
    # the GPU host must fail in seconds, not after a model load.
    listed = _read_docs_file(docs_file) if docs_file else None
    # Before the backend loads (minutes, on the GPU host): the run dir holds
    # client values, so it is a direct child of <root>/runs/ and absent,
    # empty, ours, or a pre-H1 run -- and claimed before the first dump.
    out = check_client_dir_out(args.out, subdir="runs", legacy=_RUN_DIR_SHAPES,
                               work_dir=_WORK_DIR,
                               avoid=_inputs(args, "pdfs", "splits",
                                             "docs_file"))
    claim_dir(out)
    from app.pipeline.ocr import get_backend
    backend = get_backend()
    config = RunConfig(
        model_id=os.environ.get("VLM_MODEL_ID", "default"), dpi=args.dpi,
        git_sha=_git_sha(), prompt_sha256=_prompt_sha256(),
        extra=_predict_extra(getattr(args, "detect_only", False)))
    pdfs = {p.stem: p for p in Path(args.pdfs).glob(_PDF_GLOB)}
    warn_if_throwaway_ids(args)
    anon = _anon(args, throwaway_ok=True)
    selection = {}
    if listed is not None:
        doc_ids = [d for d in listed if d in pdfs]
        absent = [d for d in listed if d not in pdfs]
        if absent:
            # Count and salted hash only: the file lists client part numbers.
            print(f"WARNING: {len(absent)} id(s) in --docs-file have no "
                  f"drawing in --pdfs (skipped): "
                  f"{sorted(anon(d) for d in absent)}", file=sys.stderr)
        selection = {"selection": "docs-file", "docs_file_ids": len(listed),
                     "docs_file_missing": len(absent)}
    else:
        doc_ids, _, _ = _select_docs(pdfs, args.splits, args.split or "dev")
        selection = {"selection": "split" if args.splits else "all"}
    predicted = skipped = 0
    failures, effective_dpi = [], {}
    for i, doc_id in enumerate(doc_ids, 1):
        tag = f"[{i}/{len(doc_ids)}] {anon(doc_id)}"
        done = _reusable_dump(out / f"{doc_id}.pred.json", config)
        if done is not None:
            skipped += 1
            effective_dpi[doc_id] = done.scale * 72.0
            print(f"{tag} skipped (already predicted)", file=sys.stderr)
            continue
        try:
            dump = predict_one(pdfs[doc_id], doc_id, args.dpi, backend, config,
                               out / _WORK_DIR,
                               detect_only=getattr(args, "detect_only", False))
        except Exception as e:
            # One unreadable drawing must cost one document, not the run. The
            # exception CLASS is recorded and its message deliberately dropped:
            # a message can carry the client's file path, and this log is meant
            # to stay safe to read.
            failures.append({"doc": anon(doc_id), "error": type(e).__name__})
            print(f"{tag} FAILED {type(e).__name__}", file=sys.stderr)
            continue
        save_dump(dump, out, expect_parent=out)
        predicted += 1
        effective_dpi[doc_id] = dump.scale * 72.0
        print(f"{tag} dpi={dump.scale * 72.0:.0f}", file=sys.stderr)
    # Oversized sheets render below the requested dpi (render.MAX_RENDER_PIXELS).
    # Naming them keeps "did the misses cluster on the clamped drawings?" an
    # answerable question rather than a guess.
    clamped = sorted(anon(d) for d, eff in effective_dpi.items()
                     if eff < args.dpi - 0.5)
    print(json.dumps({**selection,
                      "n_selected": len(doc_ids), "predicted": predicted,
                      "skipped": skipped, "failed": len(failures),
                      "clamped_dpi_docs": clamped, "failures": failures},
                     indent=1, ensure_ascii=False))
    # Partial failure still leaves a run worth pulling and scoring, so it exits
    # 0; a run that produced nothing at all is a failure.
    return 1 if failures and not (predicted or skipped) else 0


def _page_counts(pdf_dir) -> dict:
    """doc_id -> sheet count for every drawing in `pdf_dir`.

    Opened with fitz rather than probed, because page_count is the one fact
    needed here and probe_pdf also recovers balloons, which costs real time on a
    large-format sheet and would be thrown away."""
    import fitz
    out = {}
    for path in sorted(Path(pdf_dir).glob(_PDF_GLOB)):
        doc = fitz.open(path)
        try:
            out[path.stem] = doc.page_count
        finally:
            doc.close()
    return out


def _serving_backend(env=None):
    """The serving stack in effect, or None for the transformers VLM path.

    Route B serves the same base and the same adapter as route A but through
    vLLM, so without this every other recorded field matches and a vLLM run is
    indistinguishable from a transformers one -- and _reusable_dump, which
    compares the whole RunConfig, could skip documents as "already predicted"
    across a change of serving stack.

    None for "vlm" and for absent, because every dump in the campaign was
    predicted on the transformers path: recording it for them would break dump
    reuse against the whole corpus for no measurement. Absence therefore means
    transformers, never "unknown"."""
    import os          # local, matching _cmd_predict — this module has no
                       # module-scope os and predict is the only other user
    choice = (os.environ if env is None else env).get("OCR_BACKEND", "")
    return choice.lower() if choice.lower() not in ("", "vlm") else None


# Flags of score's OTHER modes, with their parser defaults: given alongside
# --reviewer-grade they would be silently ignored, which reads as if they had
# applied. A value equal to the default cannot be told from "not passed", so a flag whose default is a real value (score's --split) takes None here and its reader applies the default.
_NOT_WITH_REVIEWER_GRADE = (
    ("run", None), ("review_deck", None), ("policy_check", False),
    ("reapply_policy", False), ("gentol_check", False),
    ("phantom_profile", False), ("drop_check", False),
    ("class_check", False), ("class_out", None),
    ("second_read_check", False), ("second_read_out", None),
    ("second_read_variant", "pipeline"),
    ("proposal_check", False), ("proposal_out", None), ("proposal_source", None),
    ("balloon_model_fit", False), ("balloon_model", None), ("balloon_out", None),
    ("table_check", False), ("table_out", None),
    ("reparse_check", False), ("splits", None), ("split", None),
    ("policy_out", None), ("gentol_out", None), ("phantom_out", None),
    ("drop_out", None), ("pdfs", None), ("max_pages", None),
    ("exclude_clamped", False), ("weights", None), ("allow_partial", False),
    ("flag_rules", ""), ("drop_rules", ""), ("drop_configs", ""),
    ("drop_family", "phantom"), ("class_rules", ""), ("class_diagnostic", False),
    # grade_campaign runs with the default MatchParams; these would not reach it.
    ("assignment", "greedy"), ("reconcile_frames", "none"), ("dpi", 300))


# The reader class each OCR_BACKEND value must yield. get_backend() falls back
# to Tesseract on a load failure (reported) AND for any name it does not know,
# or a checkout without that backend (not reported), so the class is checked
# against what was asked for, not only the fallback flag.
_OCR_BACKEND_CLASSES = {"tesseract": "TesseractBackend", "paddle": "PaddleBackend",
                        "vlm": "VLMBackend", "vllm": "VLLMBackend",
                        "hybrid": "HybridBackend"}


def _resolve_second_reader():
    """(reader, normalize, normalizer_name) for --second-read-check, or None
    after printing a fixed refusal. Measuring a swapped reader, or Paddle text
    that was never normalised, under arm A's name would be a silent lie."""
    import os
    from app.pipeline.ocr import get_backend, get_vlm_fallback_reason
    choice = os.getenv("OCR_BACKEND", "tesseract").lower()
    reader = get_backend()
    if (get_vlm_fallback_reason()
            or _OCR_BACKEND_CLASSES.get(choice) != type(reader).__name__):
        print("ERROR: the OCR backend in use is not the one OCR_BACKEND names; "
              "refusing to measure it as the requested one.", file=sys.stderr)
        return None
    try:
        from app.pipeline.scan_text import normalize_scan_text as normalize
        return reader, normalize, "scan_text.normalize_scan_text"
    except ImportError:
        if choice == "paddle":
            print("ERROR: --second-read-check with OCR_BACKEND=paddle needs the "
                  "scan normaliser (app.pipeline.scan_text), which cannot be "
                  "imported; refusing to read un-normalised text.",
                  file=sys.stderr)
            return None
        # Recorded, not hidden: a digest read later says which text it parsed.
        return reader, (lambda t: t), "identity"


def _write_checked(target: Path, text: str, mode: int) -> None:
    """Write a checker-approved file target through THE atomic writer
    (outputs.write_atomic: partial, fsync, rename; a link at the partial
    name refused, the approved parent re-checked before the rename), after
    creating its parent if needed. Raises OutputRefused only."""
    from app.eval.outputs import prepare_parent, write_atomic
    prepare_parent(target)
    write_atomic(target, text, mode=mode, expect_parent=target.parent)


# Class A (counts-only digest) flags of `score`, with the kind marker each
# digest carries as its first key. A re-run may replace only a file that
# carries the same kind (outputs.check_digest_out).
_SCORE_DIGEST_FLAGS = (("policy_out", "policy-check-digest"),
                       ("gentol_out", "gentol-check-digest"),
                       ("phantom_out", "phantom-profile-digest"),
                       ("drop_out", "drop-check-digest"),
                       ("class_out", "class-check-digest"),
                       ("second_read_out", "second-read-check-digest"),
                       ("proposal_out", "proposal-check-digest"),
                       ("balloon_out", "balloon-policy-digest"),
                       ("table_out", "table-check-digest"))
# The flag that fills each of those digests, in the same order.
_SCORE_DIGEST_NEEDS = (("--policy-out", "policy_check", "--policy-check"),
                       ("--gentol-out", "gentol_check", "--gentol-check"),
                       ("--phantom-out", "phantom_profile", "--phantom-profile"),
                       ("--drop-out", "drop_check", "--drop-check"),
                       ("--class-out", "class_check", "--class-check"),
                       ("--second-read-out", "second_read_check",
                        "--second-read-check"),
                       ("--proposal-out", "proposal_check", "--proposal-check"),
                       # Either arm-C mode fills it; _cmd_score derives the attr.
                       ("--balloon-out", "balloon_check",
                        "--balloon-model-fit or --balloon-model"),
                       ("--table-out", "table_check", "--table-check"))


def _load_balloon_model(path):
    """The frozen model of a --balloon-model-fit digest, or None after a fixed
    refusal. The file is operator-supplied: nothing of its content is echoed,
    and its hash must match, so the dev and test digests provably used the
    model train selected."""
    from app.eval.balloon_model import FEATURES, model_sha256
    try:
        blob = json.loads(Path(path).read_text(encoding="utf-8"))
        model = blob["model"]
        ok_shape = (blob.get("kind") == "balloon-policy-digest"
                    and blob.get("mode") == "fit"
                    and model.get("features") == list(FEATURES))
    except Exception:
        ok_shape = False
    if not ok_shape:
        print("ERROR: --balloon-model is not a --balloon-model-fit digest.",
              file=sys.stderr)
        return None
    if model.get("tau") is None:
        print("ERROR: that fit selected no threshold (NO-GO at selection); "
              "there is nothing to apply.", file=sys.stderr)
        return None
    if model_sha256(model) != blob.get("model_sha256"):
        print("ERROR: the --balloon-model hash does not match its model; "
              "refusing an edited model.", file=sys.stderr)
        return None
    return model


def _proposal_source_available(source: str) -> bool:
    """Whether --proposal-source can run on this host. Checked before any
    client data loads: a source that raised on every page would otherwise read
    as "proposes nothing", i.e. as a NO-GO for the detector it never ran."""
    import importlib.util
    import shutil
    if source == "paddle":
        return importlib.util.find_spec("paddleocr") is not None
    return (shutil.which("tesseract") is not None
            and importlib.util.find_spec("pytesseract") is not None)


def _proposal_line_fn(source: str):
    """The per-image line finder for a --proposal-source, built once."""
    from app.eval import proposal_check as pc
    if source == "paddle":
        from app.pipeline.ocr.paddle_backend import PaddleBackend
        backend = PaddleBackend()
        return lambda image: pc.paddle_lines(image, backend)
    return pc.tesseract_lines


def _inputs(args, *names):
    """The run's inputs named on the command line, for a checker's `avoid`:
    an output may never be one of them, nor (for a directory) inside one."""
    return [getattr(args, n, None) for n in names]


def _check_score_digests(args) -> dict:
    """Every --*-out digest of a plain score, checked BEFORE anything is
    loaded or scored: a bad path fails in seconds, holding no client value.
    Each also avoids the others, so two flags cannot share one file."""
    from app.eval.outputs import check_digest_out
    given = {a: getattr(args, a, None) for a, _ in _SCORE_DIGEST_FLAGS}
    targets = {}
    for attr, kind in _SCORE_DIGEST_FLAGS:
        if given[attr]:
            others = [p for a, p in given.items() if a != attr]
            targets[attr] = check_digest_out(
                given[attr], kind,
                avoid=_inputs(args, "run", "out", "gold", "splits", "weights",
                              "pdfs", "manifest", "review_deck",
                              "balloon_model") + others)
    return targets


def _cmd_reviewer_grade(args):
    """Grade a pulled review campaign (C2 design §Outputs). Client-primary;
    gold is a cross-check.

    Three surfaces, split along the data boundary: the full report (per-row
    values, notes) goes ONLY inside a protected root; the --grade-out digest
    (counts, fixed words, salted hashes) and one stdout line are what an agent
    reads. So every error below is a FIXED sentence -- an exception message or
    a path can quote a part number, and stderr is read by agents too.

    Exit codes: 0 clean, 1 refused or failed, 3 graded but the digest does not
    reconcile (2 is argparse's usage error)."""
    from app.eval import campaign_grade
    from app.eval.campaign_records import read_records
    from app.eval.review import ReviewRefused, check_digest_path, check_report_path

    def fail(msg):
        print(f"ERROR: {msg}", file=sys.stderr)
        return 1
    if getattr(args, "show_ids", False):
        # The records are keyed by 8-hex salted hashes; real ids would join to
        # nothing, and the digest must stay salted regardless.
        return fail("--show-ids cannot be used with --reviewer-grade")
    if any(getattr(args, k, d) != d for k, d in _NOT_WITH_REVIEWER_GRADE):
        return fail("--reviewer-grade cannot be combined with another score "
                    "mode's flags; it takes only --gold, --name, --out, "
                    "--manifest and --grade-out")
    if not args.manifest:
        return fail("--reviewer-grade needs --manifest (roles + pool)")
    # Both outputs are checked BEFORE anything is read: an agent picks these
    # paths, so neither may land on gold, a dump, the pull, the manifest or
    # each other -- and a bad path fails in seconds, holding no client value.
    # resolve/is_symlink/exists and the marker read can raise OSError, and a
    # PermissionError's text IS the path -- so it is caught here, by type,
    # and never printed. ReviewRefused messages are our own fixed words.
    try:
        # --gold is an input DIRECTORY: neither output may be inside it
        # (review round 2); the pull may be a directory too.
        inputs = [args.reviewer_grade, args.manifest, args.gold]
        out = check_report_path(args.out, avoid=inputs)
        grade_out = None
        if args.grade_out:
            try:
                grade_out = check_digest_path(args.grade_out,
                                              avoid=[args.out] + inputs)
            except ReviewRefused as e:
                return fail(f"--grade-out refused: {e}")
    except ReviewRefused as e:
        return fail(f"--out refused: {e}")
    except (OSError, RuntimeError, ValueError):  # a symlink loop; a NUL byte
        return fail("output path refused")
    try:
        # A fresh salt would hash no gold id to any record's hash: every join
        # would silently fail, and the minted salt file would be left behind.
        if not salt_is_persistent():
            return fail("--reviewer-grade needs the persistent doc-id salt "
                        "(~/.claude/sindri-doc-salt or SINDRI_DOC_SALT)")
        gold_dir = Path(args.gold)
        if not gold_dir.is_dir() or not any(gold_dir.glob("*.gold.json")):
            return fail("--gold: not a directory of gold files")
    except OSError:
        return fail("input unreadable")
    try:
        records = read_records(args.reviewer_grade)
    except Exception:  # noqa: BLE001 -- not a tar, missing, torn: one fixed line
        return fail("--reviewer-grade: not a readable campaign pull")
    try:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 -- missing or not JSON
        return fail("--manifest: not a readable JSON manifest")
    try:
        gold = _load_gold_dir(gold_dir)
    except Exception:  # noqa: BLE001 -- a validation message quotes gold values
        return fail("--gold: a gold file could not be read")
    # Stamped-space gold passes the frame check when the sheets are the same
    # size, and would grade every position against the wrong frame.
    if any(g.provenance.get("originals_space") is not True for g in gold.values()):
        return fail("--gold: not ingested with --originals "
                    "(re-ingest it; stamped-space positions are wrong)")
    try:
        # gold is keyed by real part number, the records by salted hash: join
        # through the same salt, and only for drawings the pull holds.
        in_records = {d.index.get("doc_hash") for d in records.drawings.values()}
        gold_by_hash = {h: gold[d] for h, d in _anon(args).mapping(gold).items()
                        if h in in_records}
        try:
            report, digest = campaign_grade.grade_campaign(
                records, gold_by_hash, manifest, name=args.name)
        except ValueError:  # grade_campaign raises it only for a bad manifest
            return fail("--manifest: bad roles/pool")
        # Report first, digest second: a digest whose report failed to write
        # could never be checked against it.
        from app.eval.outputs import (CLIENT_FILE_MODE, DIGEST_FILE_MODE,
                                      OutputRefused)
        try:
            _write_checked(out, json.dumps(report, indent=1, ensure_ascii=False),
                           CLIENT_FILE_MODE)
        except OutputRefused:
            return fail("--out: the report could not be written")
        if grade_out is not None:
            try:
                _write_checked(grade_out, json.dumps(digest, indent=1) + "\n",
                               DIGEST_FILE_MODE)
            except OutputRefused:
                return fail("--grade-out: the digest could not be written")
        s = digest["drawings"]
        nir = "n/a" if s["not_in_records"] is None else s["not_in_records"]
        # gold=<joined>/<approved>: a wrong salt or a wrong --gold dir must be
        # visible on the one line an agent reads, not only in the digest. The
        # not-computed reasons are closed words (_gold_section tokens them).
        g = digest["gold_cross_check"]
        gold = f"gold={g['n_drawings_computed']}/{s['approved']}"
        if g["not_computed"]:
            gold += " gold_not_computed=" + ",".join(
                f"{k}:{v}" for k, v in g["not_computed"].items())
        line = (f"reviewer-grade: approved={s['approved']} pending={s['pending']} "
                f"ungradable={s['ungradable']} skipped={s['skipped']} "
                f"not_in_records={nir} {gold} reconciles={digest['reconciles']}")
        n_problems = len(digest["reconcile_problems"])
        gold_none = "gold_none_joined" in digest["reconcile_problems"]
    except Exception:  # noqa: BLE001 -- the message could quote a client value
        return fail("grading failed")
    print(line)
    if n_problems:
        # The count only: the problem keys carry hashes and belong in the
        # digest. Nonzero so a script chaining on the exit code stops here.
        print(f"reviewer-grade: PROBLEMS {n_problems}")
        if gold_none:
            print("reviewer-grade: no drawing joined to gold (wrong salt, or "
                  "--gold is not the --originals ingest)")
        return 3
    return 0


def _cmd_score(args):
    if getattr(args, "reviewer_grade", None):
        return _cmd_reviewer_grade(args)
    # The mirror of _NOT_WITH_REVIEWER_GRADE: these mean nothing to a plain
    # score, and silently ignoring them reads as if a digest had been written.
    if getattr(args, "manifest", None) or getattr(args, "grade_out", None):
        print("ERROR: --manifest and --grade-out need --reviewer-grade",
              file=sys.stderr)
        return 1
    if not args.run:
        print("ERROR: --run is required (except with --reviewer-grade)",
              file=sys.stderr)
        return 1
    args.balloon_check = bool(getattr(args, "balloon_model_fit", False)
                              or getattr(args, "balloon_model", None))
    # A digest flag without the check that fills it used to be silently
    # ignored, which reads as if a digest had been written -- the same trap
    # as --manifest without --reviewer-grade, refused just above.
    for (out_attr, _), (out_flag, check_attr, check_flag) in zip(
            _SCORE_DIGEST_FLAGS, _SCORE_DIGEST_NEEDS):
        if getattr(args, out_attr, None) and not getattr(args, check_attr, False):
            print(f"ERROR: {out_flag} needs {check_flag}", file=sys.stderr)
            return 1
    # Output paths first (H1): OutputRefused propagates to main(), which
    # prints its fixed sentence and exits 1. The report holds client values:
    # directly under <root>/reports/, replacing only a previous run report.
    report_target = check_client_file_out(
        args.out, subdir="reports", suffix=".report.json", kind="run-report",
        avoid=_inputs(args, "run", "gold", "splits", "weights", "pdfs",
                      "review_deck") + [p for a, _ in _SCORE_DIGEST_FLAGS
                                        if (p := getattr(args, a, None))])
    digest_targets = _check_score_digests(args)
    if getattr(args, "reapply_policy", False) and getattr(args, "policy_check", False):
        # --reapply-policy re-parses and re-flags every dump under the ACTIVE
        # rules before scoring, so --policy-check would then price a rule on
        # top of dumps that already carry it -- the exact "shows a delta near
        # 0, reads as a revert" trap policy_report's own gate refuses (a dump
        # whose ORIGINAL config.extra already carries active rules). Refused
        # here too, before scoring, because reapply_policy manufactures that
        # same condition rather than the dump arriving with it already.
        print("ERROR: --reapply-policy and --policy-check together price a "
              "rule on top of a dump --reapply-policy just re-flagged under "
              "that same rule -- the delta reads as ~0, i.e. a revert, not "
              "as the rule's price. Run them separately.", file=sys.stderr)
        return 1
    joint = None
    if getattr(args, "policy_check", False):
        from app.pipeline.policy_rules import DROP_RULES, FLAG_RULES
        flags = tuple(n for n in args.flag_rules.split(",") if n)
        drops = tuple(n for n in args.drop_rules.split(",") if n)
        unknown = ([n for n in flags if n not in FLAG_RULES]
                   + [n for n in drops if n not in DROP_RULES])
        if unknown:
            print(f"ERROR: unknown rule(s) {unknown}", file=sys.stderr)
            return 1
        joint = (flags, drops) if (flags or drops) else None
    drop_configs = None
    if getattr(args, "drop_check", False):
        from app.eval.drop_check import FAMILIES
        registered = FAMILIES[args.drop_family]["configs"]
        drop_configs = ([n for n in args.drop_configs.split(",") if n]
                        if args.drop_configs else list(registered))
        unknown = [n for n in drop_configs if n not in registered]
        if unknown:
            # Checked before scoring, like --policy-check's names: a typo
            # fails in seconds rather than after a full score.
            print(f"ERROR: unknown drop configuration(s) {unknown}; "
                  f"registered: {list(registered)}", file=sys.stderr)
            return 1
    class_rules = None
    if getattr(args, "class_check", False):
        from app.eval.class_check import B3_FAMILY, CANDIDATE_FLAGS
        from app.pipeline.policy_rules import POLICY_CLASS_DROPS
        b1 = (*POLICY_CLASS_DROPS, *CANDIDATE_FLAGS)
        known = (*b1, *B3_FAMILY)
        # No --class-rules prices B1's family, as before B3 existed.
        class_rules = ([n for n in args.class_rules.split(",") if n]
                       if args.class_rules else list(b1))
        unknown = [n for n in class_rules if n not in known]
        if unknown:
            # Checked before scoring, like --drop-configs.
            print(f"ERROR: unknown class rule(s) {unknown}; known: "
                  f"{list(known)}", file=sys.stderr)
            return 1
        in_b3 = [n in B3_FAMILY for n in class_rules]
        if any(in_b3) and not all(in_b3):
            print("ERROR: B1 and B3 class rules are priced on different bases; "
                  "run them separately.", file=sys.stderr)
            return 1
    if getattr(args, "second_read_check", False) and not getattr(args, "pdfs", None):
        # Fixed sentence, before anything loads: the crops are cut from the
        # drawings, and a check that ran without them could only report zeros.
        print("ERROR: --second-read-check needs --pdfs: it re-reads the drawings.",
              file=sys.stderr)
        return 1
    if (getattr(args, "second_read_variant", "pipeline") != "pipeline"
            and not getattr(args, "second_read_check", False)):
        # A variant given alone would silently do nothing and read as applied.
        print("ERROR: --second-read-variant only means something with "
              "--second-read-check.", file=sys.stderr)
        return 1
    second_reader = None
    if getattr(args, "second_read_check", False):
        # Resolved and vetted BEFORE gold, dumps or the report are touched: a
        # refused run loads no client data and leaves no report behind.
        second_reader = _resolve_second_reader()
        if second_reader is None:
            return 1
        if (args.second_read_variant in ("twopass", "lineselect")
                and not hasattr(second_reader[0], "detect_lines")):
            # Without it every row would raise inside the variant and the arm
            # would read as "second reader finds nothing" rather than as unrun.
            print("ERROR: --second-read-variant twopass/lineselect needs a reader "
                  "with detect_lines (OCR_BACKEND=paddle); refusing.",
                  file=sys.stderr)
            return 1
    # Arm B's check, vetted like the second read: before gold, dumps or the
    # report are touched, so a refused run loads no client data.
    proposal_source = getattr(args, "proposal_source", None)
    if getattr(args, "proposal_check", False):
        if not getattr(args, "pdfs", None):
            print("ERROR: --proposal-check needs --pdfs: it proposes on the "
                  "drawings.", file=sys.stderr)
            return 1
        if proposal_source is None:
            print("ERROR: --proposal-check needs --proposal-source "
                  "(tesseract or paddle); there is no default.", file=sys.stderr)
            return 1
        if not _proposal_source_available(proposal_source):
            print("ERROR: the --proposal-source named cannot run here (its OCR "
                  "package or binary is missing); refusing.", file=sys.stderr)
            return 1
    elif proposal_source is not None:
        print("ERROR: --proposal-source only means something with "
              "--proposal-check.", file=sys.stderr)
        return 1
    if getattr(args, "table_check", False) and not getattr(args, "pdfs", None):
        # B3b's tables are a property of the page, which no dump stores.
        print("ERROR: --table-check needs --pdfs: it finds tables on the drawings.",
              file=sys.stderr)
        return 1
    # Arm C. The fit SELECTS a threshold, so it may only see train; the apply
    # re-scores a frozen, hash-checked model. Both vetted before any load.
    balloon_model = None
    if getattr(args, "balloon_model_fit", False) and getattr(args, "balloon_model", None):
        print("ERROR: --balloon-model-fit or --balloon-model, not both.",
              file=sys.stderr)
        return 1
    if getattr(args, "balloon_model_fit", False) and getattr(args, "split", None) != "train":
        print("ERROR: --balloon-model-fit selects on train only (--split train).",
              file=sys.stderr)
        return 1
    if getattr(args, "balloon_model", None):
        balloon_model = _load_balloon_model(args.balloon_model)
        if balloon_model is None:
            return 1
    deck_out = getattr(args, "review_deck", None)
    if deck_out:
        # Checked BEFORE scoring: a bad path fails in seconds, and a refusal
        # that had already done the work would read as a warning.
        from app.eval.review import ReviewRefused, check_deck_path
        if not getattr(args, "pdfs", None):
            print("ERROR: --review-deck needs --pdfs -- the review crops are "
                  "cut from the drawings, and --pdfs is where they are",
                  file=sys.stderr)
            return 1
        deck_avoid = (_inputs(args, "run", "out", "gold", "splits", "weights",
                              "pdfs", "manifest", "reviewer_grade")
                      + [getattr(args, a, None) for a, _ in _SCORE_DIGEST_FLAGS])
        try:
            check_deck_path(deck_out, avoid=deck_avoid)
        except ReviewRefused as e:
            print(f"ERROR: --review-deck refused: {e}", file=sys.stderr)
            return 1
    gold = _load_gold_dir(args.gold)
    dumps = {d.doc_id: d for d in
             (load_dump(p) for p in sorted(Path(args.run).glob("*.pred.json")))}
    # --gentol-check builds its own control and arm from these ORIGINALS:
    # pricing it on dumps --reapply-policy already rewrote would apply
    # today's post-read code twice.
    original_dumps = dumps
    reapplied = None
    if getattr(args, "reapply_policy", False):
        # Post-read only: parser + review flags + ACTIVE policy rules are all
        # re-derivable from what a dump already stores, so this reproduces
        # exactly what today's code would have written -- not a re-read, and
        # not comparable as if it were one until a predict run confirms it.
        from app.eval.reapply import reapply_current_code
        from app.pipeline import conventions as _conv
        from app.pipeline import policy_rules as pr
        from app.pipeline import tables as _tables
        dumps = {doc_id: reapply_current_code(d) for doc_id, d in dumps.items()}
        reapplied = {"flag_rules": list(pr.ACTIVE_FLAG_RULES),
                    "drop_rules": list(pr.active_drop_rules()),
                    "conventions": list(_conv.ACTIVE),
                    # Drop stage 4 (B3b); re-derived only on dumps that store
                    # their tables, counted below on the scored documents.
                    "table_drop": _tables.ACTIVE_TABLE_DROP,
                    "reparsed": True}
        print("NOTE: --reapply-policy is scoring dumps re-parsed and "
              "re-flagged under today's code, not as predicted -- the "
              "numbers are DERIVED and must be quoted as such until a "
              "predict run on current code confirms them.", file=sys.stderr)
    weights = (ReviewCostWeights.model_validate_json(
                   Path(args.weights).read_text()) if args.weights
               else ReviewCostWeights())
    # Default "none", so an ordinary score run is byte-identical to before. A
    # reconciled run records the mode in match_params, which makes compare_runs
    # refuse it against an unreconciled baseline instead of crediting the
    # difference as an improvement.
    params = MatchParams(reconcile_frames=getattr(args, "reconcile_frames",
                                                  "none"),
                         assignment=getattr(args, "assignment", "greedy"))
    if params.assignment != "greedy":
        print(f"NOTE: scoring with assignment={params.assignment} — pairs are "
              f"augmented to maximum cardinality. Recorded in match_params; not "
              f"comparable to a greedy-scored run.", file=sys.stderr)
    if params.reconcile_frames != "none":
        print(f"NOTE: scoring with reconcile_frames={params.reconcile_frames} — "
              f"gold positions are mapped into each dump's page space. This is a "
              f"DIAGNOSTIC scoring mode; the result is not comparable to a run "
              f"scored without it.", file=sys.stderr)
    max_pages = getattr(args, "max_pages", None)
    if max_pages is not None and not getattr(args, "pdfs", None):
        # Silently scoring the full corpus while the operator believes it was
        # filtered would misattribute the difference to whatever else changed.
        print("ERROR: --max-pages needs --pdfs — page counts are only in the "
              "drawings themselves, and there is nowhere else to read them",
              file=sys.stderr)
        return 1
    # Split members come from GOLD, not from gold-intersect-dumps: a member with
    # no dump has to survive selection to be COUNTED as missing. Intersecting
    # first is what let two runs be scored mid-flight on 2026-09-14 -- 5 of 15
    # documents and 7 of 19 -- and print headline numbers that read like
    # results. The "gold docs without dumps" warning could not catch it: it is
    # computed over the whole gold set, so on a dev run it always names the ~80
    # documents that are simply in other splits, and a warning that fires
    # identically on every healthy run carries no signal.
    expected, sp_hash, sp_name = _select_docs(set(gold), args.splits, args.split or "dev")
    anon = _anon(args)
    missing_preds = sorted(d for d in expected if d not in dumps)
    # A missing dump has two causes that need opposite answers, and telling them
    # apart needs the drawings. On 2026-09-15 the test split was refused with
    # "wait for the run" when the run had finished hours earlier: the split
    # names 20 gold documents and the corpus holds a drawing for only 19, so the
    # twentieth could never be predicted. `predict` selects on the drawings it
    # can find, which is why it stopped at 19 and reported no failure.
    if missing_preds and getattr(args, "pdfs", None):
        drawn = {p.stem for p in Path(args.pdfs).glob(_PDF_GLOB)}
        undrawable = [d for d in missing_preds if d not in drawn]
        if undrawable:
            # Structural, exactly like multi-sheet and oversized: charging these
            # gold rows as missed at w=10 would measure a data-delivery gap
            # rather than the model. Printed, never silent, so "we support N of
            # M" stays answerable.
            print(f"excluded {len(undrawable)} gold document(s) with no drawing "
                  f"in --pdfs: {[anon(d) for d in undrawable]}", file=sys.stderr)
            undrawable_set = set(undrawable)
            expected = [d for d in expected if d not in undrawable_set]
            missing_preds = [d for d in missing_preds if d not in undrawable_set]
    # PARTIAL means some-but-not-all. A run with no overlapping dumps at all is
    # a different fault -- an empty or mismatched run directory -- and the
    # "no documents scored" error below names it better than "this run has not
    # finished predicting" would.
    if (missing_preds and len(missing_preds) < len(expected)
            and not getattr(args, "allow_partial", False)):
        cause = ("this run has not finished predicting"
                 if getattr(args, "pdfs", None) else
                 "either this run has not finished predicting or those gold "
                 "documents have no drawing — pass --pdfs to tell the two "
                 "apart, because they need opposite answers")
        print(f"ERROR: {len(missing_preds)} of {len(expected)} document(s) in split "
              f"{sp_name!r} have no prediction dump — {cause}. Scoring it would "
              f"produce a number over a different document set than every "
              f"control it will be compared against, and _check_comparable "
              f"cannot catch that because the report would simply describe the "
              f"smaller set. Wait for the run, or pass --allow-partial to score "
              f"it deliberately. Missing: "
              f"{[anon(d) for d in missing_preds]}", file=sys.stderr)
        return 1
    doc_ids = [d for d in expected if d in dumps]
    if max_pages is not None:
        pages = _page_counts(args.pdfs)
        unknown = [d for d in doc_ids if d not in pages]
        if unknown:
            print(f"ERROR: no drawing found for {len(unknown)} scored document(s) "
                  f"{[anon(d) for d in unknown]}, so their page count is unknown. "
                  f"Refusing to guess — point --pdfs at the corpus these dumps "
                  f"were predicted from", file=sys.stderr)
            return 1
        dropped = [d for d in doc_ids if pages[d] > max_pages]
        doc_ids = [d for d in doc_ids if pages[d] <= max_pages]
        if dropped:
            print(f"excluded {len(dropped)} drawing(s) over {max_pages} "
                  f"sheet(s): {[anon(d) for d in dropped]}", file=sys.stderr)
    orphan_dumps = sorted((set(gold) & set(dumps)) ^ set(dumps))
    if orphan_dumps:
        print(f"WARNING: dumps without gold (excluded): "
              f"{[anon(d) for d in orphan_dumps]}", file=sys.stderr)
    orphan_gold = sorted(set(gold) - set(dumps))
    if orphan_gold:
        print(f"WARNING: gold docs without dumps (excluded): "
              f"{[anon(d) for d in orphan_gold]}", file=sys.stderr)
    if getattr(args, "exclude_clamped", False):
        # scale is render pixels per PDF point, so effective dpi is scale * 72.
        # A page the renderer had to clamp comes back below the dpi asked for.
        # The tolerance absorbs the rounding in that conversion; it is not a
        # judgement about how much clamping is acceptable.
        want = float(getattr(args, "dpi", 300))
        clamped = [d for d in doc_ids if dumps[d].scale * 72.0 < want - 1.0]
        doc_ids = [d for d in doc_ids if d not in set(clamped)]
        if clamped:
            print(f"excluded {len(clamped)} oversized (render-clamped) "
                  f"drawing(s) as out of scope: {[anon(d) for d in clamped]}",
                  file=sys.stderr)

    scores = [score_doc(dumps[d], gold[d], weights, params) for d in doc_ids]
    if len(scores) == 0:
        print("ERROR: no documents scored (no gold/dump overlap in selected "
              "split)", file=sys.stderr)
        return 1
    configs = {(dumps[d].config.model_id, dumps[d].config.dpi,
               dumps[d].config.git_sha, dumps[d].config.prompt_sha256)
              for d in doc_ids}
    if len(configs) > 1:
        # Model ids, dpi, git sha, prompt hash: no client value, and the
        # operator needs them to see which arm leaked in.
        raise RunnerError(f"mixed configs in run dir: {sorted(configs)} — "
                         f"re-predict the full split with one config")
    config = dumps[doc_ids[0]].config
    report = aggregate(args.name, config, weights, params, scores,
                       splits_hash=sp_hash, split_used=sp_name,
                       max_pages=max_pages,
                       exclude_clamped=getattr(args, "exclude_clamped", False),
                       missing_dumps=len(missing_preds))
    if reapplied is not None:
        # Scored documents whose dump stores no table regions (predicted before
        # B3b shipped): stage 4 could not be re-derived there, so the derived
        # number lacks it on exactly these -- the plain-rectangle filter's trap
        # (D1), said out loud instead of silently. 0 = the stage ran on all.
        # None when the stage is off: nothing was skipped for lack of tables.
        reapplied["table_drop_not_measured"] = (
            sum(dumps[d].result.table_regions is None for d in doc_ids)
            if reapplied.get("table_drop") else None)
    report.reapplied_policy = reapplied
    _write_checked(report_target, report.model_dump_json(indent=1),
                   CLIENT_FILE_MODE)
    print(f"{args.name}: docs={len(scores)} "
          f"mean_review_cost={report.mean_review_cost:.2f} "
          f"recall={report.micro_recall:.3f} "
          f"escaped_rate={report.escaped_rate:.3f}")
    # A DIAGNOSTIC that deliberately does not touch the written report: it
    # re-parses raw_text with today's parser and prices a hypothetical parser
    # change, so the report stays exactly as comparable as it was.
    if getattr(args, "reparse_check", False):
        from app.eval.reparse import reparse_report
        print(json.dumps(reparse_report(dumps, gold, scores), indent=1))
    # A DIAGNOSTIC like --reparse-check: prices each policy rule by re-scoring
    # transformed copies of the dumps, and leaves the written report exactly
    # as comparable as it was.
    if getattr(args, "policy_check", False):
        from app.eval.policy_check import policy_report
        pr = policy_report(dumps, gold, doc_ids, weights, params, joint=joint)
        blob = json.dumps(pr, indent=1)
        if "policy_out" in digest_targets:
            write_json_digest(digest_targets["policy_out"],
                              "policy-check-digest", pr)
        print(blob)
    # The general-tolerance gate (registration 2026-10-05 §4): counts and
    # salted ids only, to a file, because '>' redirects are denied.
    if getattr(args, "gentol_check", False):
        from app.eval.gentol_check import gentol_report
        gr = gentol_report(original_dumps, gold, doc_ids, weights, params,
                           anonymizer=_anon(args))
        if "gentol_out" in digest_targets:
            write_json_digest(digest_targets["gentol_out"],
                              "gentol-check-digest", gr)
        print(f"gentol-check: would_fix={gr['would_fix']} "
              f"would_break={gr['would_break']} "
              f"gate={gr['verdict']} reconciles={gr['reconciles']}")
    # Where the phantoms sit among the DELIVERED values, by gold-free signal
    # (docs/plans/2026-10-06-phantom-arm-design.md). Profiles the dumps as
    # scored -- after --reapply-policy when given -- because the question is
    # what today's code would ship. Run it on TRAIN only.
    if getattr(args, "phantom_profile", False):
        from app.eval.phantom_profile import phantom_profile
        pp = phantom_profile(dumps, scores, doc_ids)
        if "phantom_out" in digest_targets:
            write_json_digest(digest_targets["phantom_out"],
                              "phantom-profile-digest", pp)
        t = pp["totals"]
        print(f"phantom-profile: delivered={t['delivered']} "
              f"correct={t['correct']} escaped={t['escaped']} "
              f"phantom={t['phantom']} reconciles={pp['reconciles']}")
    # The registered phantom drops (2026-10-06): control and arms both built
    # from the ORIGINAL dumps through today's post-read code, so --reapply-policy
    # alongside cannot apply that code twice.
    if drop_configs is not None:
        from app.eval.drop_check import drop_report
        dr = drop_report(original_dumps, gold, doc_ids, weights, params,
                         configs=drop_configs, family=args.drop_family)
        if "drop_out" in digest_targets:
            write_json_digest(digest_targets["drop_out"],
                              "drop-check-digest", dr)
        print(f"drop-check: control delivered_precision="
              f"{dr['control']['delivered_precision']} selected={dr['selected']}")
    # The ballooning-policy candidates (2026-11-28): control and arms built
    # from the ORIGINAL dumps through a PINNED post-read policy, so
    # --reapply-policy alongside cannot apply today's code twice.
    if class_rules is not None:
        from app.eval.class_check import class_report
        cr = class_report(original_dumps, gold, doc_ids, weights, params,
                          rules=class_rules,
                          diagnostic_only=args.class_diagnostic)
        if "class_out" in digest_targets:
            write_json_digest(digest_targets["class_out"],
                              "class-check-digest", cr)
        print(f"class-check: {len(cr['rules'])} rule(s) "
              f"diagnostic_only={cr['diagnostic_only']}")
    # B3b (2026-12-07): like --class-check it re-applies its own PINNED base to
    # the stored dumps, so it reads them as stored, not as --reapply-policy left them.
    if getattr(args, "table_check", False):
        from app.eval.table_check import table_check
        drawings = {pth.stem: pth for pth in Path(args.pdfs).glob(_PDF_GLOB)}
        tc = table_check(original_dumps, gold, doc_ids, drawings, weights, params)
        if "table_out" in digest_targets:
            write_json_digest(digest_targets["table_out"], "table-check-digest", tc)
        c, a = tc["control"], tc["after"]
        print(f"table-check: tables={tc['tables']} docs_with={tc['docs_with_tables']} "
              f"fired={tc['dropped']['fired']} "
              f"false={c['counts'].get('false_detection', 0)}"
              f"->{a['counts'].get('false_detection', 0)} "
              f"missed={c['counts'].get('missed', 0)}->{a['counts'].get('missed', 0)} "
              f"delivered={c['delivered_precision']}->{a['delivered_precision']} "
              f"passes={tc['passes']}")
    # The second-reader check (arm A, 2026-12-03): reads the SCORED dumps (after
    # --reapply-policy if given) because it holds the score's own pairs fixed;
    # the report itself is untouched, like every other diagnostic here.
    if getattr(args, "second_read_check", False):
        from app.eval.reparse import _dump_conventions
        from app.eval.second_read import (rasteriser_version, read_rows,
                                          second_read_report)
        from app.pipeline import conventions as conv
        reader, normalize, norm_name = second_reader
        # reader/normalize/norm_name were resolved and checked up front.
        drawings = {pth.stem: pth for pth in Path(args.pdfs).glob(_PDF_GLOB)}
        reads, statuses = {}, {}
        variant = args.second_read_variant
        for d in doc_ids:
            if d in drawings:
                reads[d], statuses[d] = read_rows(dumps[d], drawings[d], reader,
                                                  normalize, variant=variant)
            else:
                statuses[d] = "no_drawing"
        # The control was parsed under ACTIVE conventions when --reapply-policy
        # re-derived it, else under the dump's own (reparse's rule).
        conventions_for = ((lambda _d: conv.ACTIVE)
                           if getattr(args, "reapply_policy", False)
                           else _dump_conventions)
        sr = second_read_report(dumps, gold, scores, reads, statuses,
                                conventions_for=conventions_for,
                                backend=type(reader).__name__,
                                normalizer=norm_name,
                                rasteriser=rasteriser_version(),
                                # Arm A parsed with the pipeline's parser; every A2
                                # variant reads like the scan tool and parses so.
                                variant=variant,
                                parse_mode=("pipeline" if variant == "pipeline"
                                            else "scan"))
        if "second_read_out" in digest_targets:
            write_json_digest(digest_targets["second_read_out"],
                              "second-read-check-digest", sr)
        print(f"second-read[{variant}]: pairs={sr['gate:n_pairs']} identical={sr['gate:identical']} "
              f"errors={sr['gate:paddle_error']} use1 fix={sr['use1:fix']} "
              f"break={sr['use1:break']} use3 caught={sr['use3:caught_escaped']} "
              f"cost={sr['use3:cost_correct']}")
    # Arm B (2026-12-04): proposals on the SCORED dumps (after --reapply-policy
    # if given), so the isolated misses are today's; the report is untouched.
    if getattr(args, "proposal_check", False):
        from app.eval.proposal_check import collect_lines, proposal_check
        line_fn = _proposal_line_fn(proposal_source)
        drawings = {pth.stem: pth for pth in Path(args.pdfs).glob(_PDF_GLOB)}
        pc = proposal_check(dumps, gold, scores, drawings, params,
                            lambda image: collect_lines(image, line_fn),
                            source=proposal_source)
        if "proposal_out" in digest_targets:
            write_json_digest(digest_targets["proposal_out"],
                              "proposal-check-digest", pc)
        print(f"proposal-check[{proposal_source}]: docs={pc['docs']} "
              f"isolated={pc.get('isolated', 0)} "
              f"covered={pc.get('isolated_covered', 0)} "
              f"far_per_doc={pc['far_per_doc']} "
              f"mismatch={pc['scale_mismatch']}/{pc['page_mismatch']} "
              f"no_drawing={pc['no_drawing']} selected={pc['selected']}")
        sel = pc["filters"].get(pc["selected"]) if pc["selected"] else None
        if sel:
            print(f"proposal-filter[{pc['selected']}]: "
                  f"covered={sel['isolated_covered']} "
                  f"far_per_doc={sel['far_per_doc']}")
    # Arm C (2026-12-06): on the SCORED dumps (after --reapply-policy if
    # given), so the model learns and is priced against today's policy.
    if getattr(args, "balloon_model_fit", False):
        from app.eval.balloon_model import fit_check
        try:
            bm = fit_check(dumps, scores)
        except ValueError:
            print("ERROR: --balloon-model-fit needs at least 5 scored documents.",
                  file=sys.stderr)
            return 1
        if "balloon_out" in digest_targets:
            write_json_digest(digest_targets["balloon_out"],
                              "balloon-policy-digest", bm)
        print(f"balloon-model[fit]: rows={bm['n_rows']} "
              f"positive={bm['n_positive']} docs={bm['n_docs']} "
              f"oof_auc={bm['oof_auc']} tau={bm['tau']}")
    if balloon_model is not None:
        from app.eval.balloon_model import apply_check
        bm = apply_check(balloon_model, dumps, gold, doc_ids, weights, params,
                         split=sp_name)
        if "balloon_out" in digest_targets:
            write_json_digest(digest_targets["balloon_out"],
                              "balloon-policy-digest", bm)
        print(f"balloon-model[apply:{sp_name}]: flagged={bm['n_flagged_by_model']} "
              f"phantoms={bm['flagged']['phantoms']} "
              f"correct={bm['flagged']['correct']} "
              f"delivered={bm['base']['delivered_precision']}"
              f"->{bm['arm']['delivered_precision']} "
              f"passes={bm['keep']['passes']}")
    # The review deck holds client text, so it goes to a file inside a
    # protected root and only its row COUNT is printed -- this stdout may be an
    # agent's context.
    if deck_out:
        from app.eval.review import build_deck, collect_gdt_rows, write_deck
        pdfs = Path(args.pdfs)
        n = write_deck(deck_out, build_deck(
            collect_gdt_rows(dumps, gold, scores), args.name,
            originals_dir=pdfs, stamped_dir=pdfs.parent / "stamped"),
            avoid=deck_avoid)
        print(f"review deck: {n} row(s) for a human reviewer. It contains "
              f"client data -- the operator opens it with review-serve, "
              f"never an agent.")
    return 0


def _cmd_review_tally(args):
    """For the OPERATOR's terminal: counts from a reviewed deck. Deliberately
    not in the agent guard's allowlist -- the deck lives in a protected root.
    Its output is closed-vocabulary counts only, so it is the one thing from
    the review that may be shared or committed."""
    from app.eval.review import (KIND, ReviewRefused, load_answers, load_deck,
                                 tally)
    try:
        # The tally's first key is already `"kind": <the deck's kind>` (load_deck
        # refuses any other), and review-serve's Finish writes the same file;
        # that kind is therefore its marker, so the two may replace each
        # other's output and nothing else.
        target = (check_digest_out(args.out, KIND, avoid=_inputs(args, "deck"))
                  if args.out else None)
        deck = load_deck(args.deck)
        t = tally(deck, load_answers(args.deck, deck))
        if target is not None:
            write_json_digest(target, KIND, t)
    except ReviewRefused as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(json.dumps(t, indent=1, ensure_ascii=False))
    return 0


def _cmd_review_serve(args):
    """For the OPERATOR: the local review app. Never an agent's command -- it
    serves client text, and is absent from the guard's allowlist on purpose."""
    from app.eval.review import ReviewRefused
    from app.eval.review_server import serve
    try:
        return serve(args.deck, args.tally_out, args.port)
    except ReviewRefused as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


def _cmd_campaign_deck(args):
    """For the OPERATOR: the drill-down into a graded campaign. Never an
    agent's command -- it serves client values, and is absent from the
    guard's allowlist on purpose. Refusals are fixed sentences."""
    from app.eval import campaign_deck
    from app.eval.review import ReviewRefused
    try:
        return campaign_deck.serve(args.report, args.pdfs, args.port)
    except ReviewRefused as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


def _cmd_compare(args):
    target = (check_digest_out(args.out, "run-comparison-digest",
                               avoid=_inputs(args, "report_a", "report_b"))
              if args.out else None)
    a = RunReport.model_validate_json(Path(args.report_a).read_text())
    b = RunReport.model_validate_json(Path(args.report_b).read_text())
    # Built BEFORE the comparison: compare_runs raises on incomparability, and
    # that message used to interpolate the raw doc_id straight to the terminal.
    anon = _anon(args)
    try:
        cmp = compare_runs(a, b, anonymizer=anon)
    except ValueError as e:
        print(f"NOT COMPARABLE: {e}", file=sys.stderr)
        return 1
    cmp["per_doc_deltas"] = {anon(k): v for k, v in cmp["per_doc_deltas"].items()}
    out = json.dumps(cmp, indent=1, ensure_ascii=False)
    if target is not None:
        write_json_digest(target, "run-comparison-digest", cmp)
    print(out)
    for w in cmp["warnings"]:
        print(f"WARNING: {w}", file=sys.stderr)
    return 0


def _cmd_summary(args):
    """The ONLY sanctioned way to look at a run: aggregate metrics, hashed ids,
    no client values. Safe to show an AI agent, commit, or paste in a ticket."""
    target = (check_digest_out(args.out, "run-summary-digest",
                               avoid=_inputs(args, "report"))
              if args.out else None)
    report = RunReport.model_validate_json(
        Path(args.report).read_text(encoding="utf-8"))
    anon = _anon(args)
    digest = summarize(report, anon)
    if args.per_doc:
        digest["per_doc"] = per_doc_rows(report, anon)
    out = json.dumps(digest, indent=1, ensure_ascii=False)
    if target is not None:
        write_json_digest(target, "run-summary-digest", digest)
    print(out)
    return 0


class _QuietParser(argparse.ArgumentParser):
    """argparse quotes the offending VALUE in its errors ("unrecognized
    arguments: --outt <path>", an invalid choice), and this CLI's stderr is
    read by agents -- a path or a part number would travel with it. A usage
    error is one fixed line, exit 2 as before; --help is untouched.
    Subparsers inherit this class (add_subparsers defaults to type(self))."""

    def error(self, message):
        self.exit(2, "ERROR: bad arguments (see --help)\n")


# Duplicated from second_read.VARIANTS so the runner stays lazy about that
# module's heavy imports; a test pins the two together.
_SECOND_READ_VARIANTS = ("pipeline", "tight", "twopass", "lineselect")


def main(argv=None) -> int:
    ap = _QuietParser(prog="python -m app.eval.runner")
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--show-ids", action="store_true",
                        help="print real part numbers instead of salted "
                             "hashes; for a human terminal only, never for an "
                             "AI agent")

    p = sub.add_parser("probe", parents=[common])
    p.add_argument("dir")
    p.add_argument("--summary", action="store_true",
                   help="one aggregate object instead of one line per document")
    p.add_argument("--cv-report", action="store_true",
                   help="calibration for rendered-page detection: ink colour, "
                        "contour sizes, and where the pipeline drops out")
    p.add_argument("--shapes", action="store_true",
                   help="calibration diagnostic: shape sizes, primitives, and "
                        "whether digit words land inside a candidate outline")
    p.set_defaults(fn=_cmd_probe)
    p = sub.add_parser("headers", parents=[common])
    p.add_argument("dir")
    p.add_argument("--summary", action="store_true",
                   help="group sheets by header signature instead of one line each")
    p.add_argument("--captions", action="store_true",
                   help="also report captions shared across workbooks (slow: "
                        "re-reads every file)")
    p.add_argument("--min-docs", type=int, default=5,
                   help="a caption must appear in this many workbooks to be shown")
    p.set_defaults(fn=_cmd_headers)

    p = sub.add_parser("summary", parents=[common])
    p.add_argument("report"); p.add_argument("--out", default=None)
    p.add_argument("--per-doc", action="store_true",
                   help="add one counts-only row per drawing (hashed ids)")
    p.set_defaults(fn=_cmd_summary)

    p = sub.add_parser("ingest", parents=[common])
    p.add_argument("--summary", action="store_true",
                   help="print join aggregates instead of per-document warnings")
    p.add_argument("--cv", action="store_true",
                   help="read balloons off the rendered page for rows the text "
                        "layer cannot locate (slower: renders + OCRs each page)")
    p.add_argument("--pdfs", required=True); p.add_argument("--excel", required=True)
    p.add_argument("--out", required=True); p.add_argument("--variants", default=None)
    p.add_argument("--originals", default=None,
                   help="clean drawings the PIPELINE reads. --pdfs must be the "
                        "STAMPED set (only it carries balloons); pass this and "
                        "recovered positions are mapped into the originals' page "
                        "space. Without it gold geometry stays in the stamped "
                        "sheet's space, which cost the Rung-0 baseline 141 "
                        "matches. Changes gold_hash, so re-score any report.")
    p.set_defaults(fn=_cmd_ingest)

    p = sub.add_parser("variants", parents=[common])
    p.add_argument("--pdfs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--limit", type=int, default=None,
                   help="keep only the N most atypical drawings")
    p.set_defaults(fn=_cmd_variants)

    p = sub.add_parser("split", parents=[common])
    p.add_argument("--gold", required=True); p.add_argument("--out", required=True)
    p.add_argument("--seed", type=int, default=13)
    p.set_defaults(fn=_cmd_split)

    p = sub.add_parser("predict", parents=[common])
    p.add_argument("--pdfs", required=True); p.add_argument("--out", required=True)
    p.add_argument("--dpi", type=int, default=300)
    # --split defaults to None (read as dev) so an explicit one next to
    # --docs-file can be refused rather than silently ignored.
    p.add_argument("--splits", default=None); p.add_argument("--split", default=None)
    p.add_argument("--docs-file", default=None,
                   help="predict only the ids listed in this file (one per "
                        "line; blank lines and # comments ignored). For a "
                        "preview on a few hand-picked drawings; never a split, "
                        "so mutually exclusive with --splits/--split")
    p.add_argument("--detect-only", action="store_true",
                   help="stop after detection and write boxes with no "
                        "transcription. For building training crops: reads are "
                        "the bulk of per-document time, so this is much cheaper "
                        "-- but the dumps carry NO values and must never be "
                        "scored. Recorded in RunConfig.extra.")
    p.set_defaults(fn=_cmd_predict)

    p = sub.add_parser("score", parents=[common])
    # --run is required in every mode except --reviewer-grade, which grades a
    # pull tar instead of a predict run; _cmd_score enforces it.
    p.add_argument("--run", default=None)
    p.add_argument("--gold", required=True,
                   help="gold directory. With --reviewer-grade it MUST be the "
                        "gold ingested with --originals: the campaign renders "
                        "the clean original, and stamped-sheet gold of the "
                        "same page size passes the frame check with every "
                        "position wrong")
    p.add_argument("--name", required=True)
    p.add_argument("--out", required=True,
                   help="the report. With --reviewer-grade it holds the "
                        "client's per-row values and notes, so it must be "
                        "inside a protected root")
    p.add_argument("--reviewer-grade", default=None, metavar="PULL_TAR",
                   help="grade a pulled review campaign (C2) instead of a "
                        "predict run: needs --manifest; prints one count line")
    p.add_argument("--manifest", default=None,
                   help="with --reviewer-grade: the share_select manifest "
                        "(roles + pool)")
    p.add_argument("--grade-out", default=None,
                   help="with --reviewer-grade: write the counts-only digest "
                        "here (for docs/eval/)")
    # --split has no parser default here: an explicit "--split dev" next to
    # --reviewer-grade must be distinguishable from "not passed" (H9). Score
    # reads it as `args.split or "dev"`.
    p.add_argument("--splits", default=None); p.add_argument("--split", default=None)
    p.add_argument("--weights", default=None)
    p.add_argument("--pdfs", default=None,
                   help="source drawings, needed only to read page counts for "
                        "--max-pages")
    p.add_argument("--dpi", type=int, default=300,
                   help="the dpi the run REQUESTED; a dump rendered below it "
                        "was clamped. Only read by --exclude-clamped.")
    p.add_argument("--allow-partial", action="store_true",
                   help="score a run that has not finished predicting. The "
                        "count is recorded in the report as missing_dumps, "
                        "because a partial number must never be quotable "
                        "later without its caveat.")
    p.add_argument("--exclude-clamped", action="store_true",
                   help="drop render-clamped (oversized) sheets as out of "
                        "scope. render.py clamps any page over the pixel "
                        "budget, and raising that budget was measured and lost, "
                        "so these sheets need tiling that does not exist.")
    p.add_argument("--max-pages", type=int, default=None,
                   help="score only drawings with at most this many sheets. "
                        "render_page reads sheet 1 only, so gold on later "
                        "sheets is an unrecoverable miss. Off by default: every "
                        "committed measurement scored the whole split.")
    p.add_argument("--reconcile-frames", choices=("none", "scale", "center"),
                   default="none",
                   help="DIAGNOSTIC: map gold balloon positions into each dump's "
                        "page space before matching. Gold geometry comes from the "
                        "stamped drawings and predictions from the clean "
                        "originals; where those pages differ in extent the two "
                        "are not comparable. Recorded in match_params, so a "
                        "reconciled report refuses to compare against a plain one.")
    p.add_argument("--assignment", choices=("greedy", "max_cardinality"), default="greedy",
                   help="DIAGNOSTIC. greedy (default) is what every report has "
                        "used; it strands a gold row whenever its only in-gate "
                        "prediction is nearest a different row. max_cardinality "
                        "augments those back, but measured on dev it recovered 26 "
                        "misses by destroying 27 correct pairings and cut field "
                        "accuracy on matched rows from 36.4%% to 25.4%% -- it "
                        "maximises pairings, not true ones. Recorded in "
                        "match_params.")
    p.add_argument("--reparse-check", action="store_true",
                   help="DIAGNOSTIC: re-parse each matched pair's raw_text with "
                        "today's parser and print how many rows a parser change "
                        "would fix or break. Counts only, no values. Does not "
                        "alter the written report. On an unmodified parser "
                        "identical must equal n_pairs -- anything else means the "
                        "hint reconstruction is wrong, not the parser.")
    p.add_argument("--policy-check", action="store_true",
                   help="price every flag/drop rule in policy_rules by "
                        "re-scoring transformed dumps; the report is untouched")
    p.add_argument("--policy-out", default=None,
                   help="write the --policy-check JSON here (counts only) -- "
                        "the guard denies '>' redirects")
    p.add_argument("--flag-rules", default="",
                   help="comma-separated flag rules to price as a JOINT set")
    p.add_argument("--drop-rules", default="",
                   help="comma-separated drop rules to price as a JOINT set")
    p.add_argument("--gentol-check", action="store_true",
                   help="DIAGNOSTIC: price fill_general_tolerance (ISO 2768) "
                        "by re-scoring today's post-read code with and "
                        "without it; counts only; the report is untouched")
    p.add_argument("--gentol-out", default=None,
                   help="write the --gentol-check JSON here (counts only)")
    p.add_argument("--phantom-profile", action="store_true",
                   help="DIAGNOSTIC: delivered (unflagged) predictions by "
                        "outcome and gold-free signal; counts only. TRAIN only "
                        "-- profiling dev/test makes them selection data")
    p.add_argument("--phantom-out", default=None,
                   help="write the --phantom-profile JSON here (counts only)")
    p.add_argument("--drop-check", action="store_true",
                   help="DIAGNOSTIC: price the registered phantom-drop "
                        "configurations on delivered precision; counts only")
    p.add_argument("--drop-configs", default="",
                   help="comma-separated configurations to price (default: "
                        "all registered). Dev and test price ONLY the one "
                        "selected on train")
    p.add_argument("--drop-family", default="phantom",
                   choices=("phantom", "verifier"),
                   help="which registered family to price: the phantom drops "
                        "(control = stage 1) or the verifier (control = "
                        "stages 1 and 2)")
    p.add_argument("--drop-out", default=None,
                   help="write the --drop-check JSON here (counts only)")
    p.add_argument("--class-check", action="store_true",
                   help="DIAGNOSTIC: price the ballooning-policy candidates "
                        "(never-balloon classes, material_core) as a third "
                        "drop stage over a pinned policy; counts only")
    p.add_argument("--class-rules", default="",
                   help="comma-separated candidates to price (default: all). "
                        "Dev and test price ONLY those selected on train")
    p.add_argument("--class-diagnostic", action="store_true",
                   help="with --class-check: firings and raw-text shapes "
                        "only, no price -- run BEFORE registering predictions")
    p.add_argument("--class-out", default=None,
                   help="write the --class-check JSON here (counts only)")
    p.add_argument("--second-read-check", action="store_true",
                   help="DIAGNOSTIC: re-read every scored row's crop with the "
                        "OCR_BACKEND reader (arm A: PaddleOCR) and count what the "
                        "three registered uses would do; needs --pdfs; counts only")
    p.add_argument("--second-read-variant", choices=_SECOND_READ_VARIANTS,
                   default="pipeline",
                   help="with --second-read-check (arm A2): how the second read is "
                        "cut and parsed; twopass/lineselect need a reader with "
                        "detect_lines (PaddleBackend)")
    p.add_argument("--second-read-out", default=None,
                   help="write the --second-read-check JSON here (counts only)")
    p.add_argument("--proposal-check", action="store_true",
                   help="CPU (arm B): count text-detector proposals landing on "
                        "misses the detector never boxed (needs --pdfs and "
                        "--proposal-source); the report is untouched")
    p.add_argument("--proposal-source", choices=("tesseract", "paddle"),
                   default=None,
                   help="with --proposal-check: the text detector proposing lines")
    p.add_argument("--proposal-out", default=None,
                   help="write the --proposal-check JSON here (counts only)")
    p.add_argument("--table-check", action="store_true",
                   help="B3b: price dropping rows inside ruled tables, found on "
                        "the rendered drawings (needs --pdfs); report untouched")
    p.add_argument("--table-out", default=None,
                   help="write the --table-check JSON here (counts only)")
    p.add_argument("--balloon-model-fit", action="store_true",
                   help="arm C: fit the ballooning-policy classifier and select "
                        "its threshold (train only); the report is untouched")
    p.add_argument("--balloon-model", default=None,
                   help="arm C: apply a frozen --balloon-model-fit digest as a "
                        "final flag and re-score")
    p.add_argument("--balloon-out", default=None,
                   help="write the arm-C fit or apply JSON here (coefficients "
                        "and counts only)")
    p.add_argument("--reapply-policy", action="store_true",
                   help="score as if today's parser and ACTIVE policy rules "
                        "had produced the dumps -- DERIVED, exact for "
                        "post-read changes; recorded in the report")
    p.add_argument("--review-deck", default=None,
                   help="write the operator's review deck -- the gdt rows "
                        "wrong in char_type ONLY -- to this path. It holds "
                        "client text, so it must be inside a protected root "
                        "and must not exist yet. Needs --pdfs. Only a row "
                        "count is printed. Open it with review-serve.")
    p.set_defaults(fn=_cmd_score)

    p = sub.add_parser("review-tally", parents=[common])
    p.add_argument("deck")
    p.add_argument("--out", default=None,
                   help="write the counts here, e.g. docs/eval/"
                        "gdt-review-tally.json -- counts only, safe to commit")
    p.set_defaults(fn=_cmd_review_tally)

    p = sub.add_parser("review-serve", parents=[common])
    p.add_argument("deck")
    p.add_argument("--tally-out", default="docs/eval/gdt-review-tally.json",
                   help="where Finish writes the counts-only tally; relative "
                        "paths resolve against the current directory")
    p.add_argument("--port", type=int, default=0,
                   help="default: any free port")
    p.set_defaults(fn=_cmd_review_serve)

    p = sub.add_parser(
        "campaign-deck", parents=[common],
        help="OPERATOR ONLY: browse a graded campaign's corrections with crops",
        description="The operator's drill-down into a campaign grading report: "
                    "per correction bucket, example rows with crops of the "
                    "original drawing. It serves CLIENT VALUES on localhost "
                    "behind a session token -- run it from your own terminal; "
                    "an agent never runs it or accepts its link.")
    p.add_argument("--report", required=True,
                   help="the .grade.json report `score --reviewer-grade` wrote "
                        "inside a protected root")
    p.add_argument("--pdfs", required=True,
                   help="the campaign's ORIGINAL drawings (corpus/originals), "
                        "matched to the report by salted hash of the file stem")
    p.add_argument("--port", type=int, default=0,
                   help="default: any free port")
    p.set_defaults(fn=_cmd_campaign_deck)

    p = sub.add_parser("verify", parents=[common])
    # GPU-host command (docs/plans/2026-10-07-verifier-registration.md §3):
    # verifier verdicts for the rows today's code would ship unflagged,
    # written into a copy of --run's dumps. Never scores: gold is not there.
    p.add_argument("--run", required=True)
    p.add_argument("--pdfs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--splits", default=None)
    p.add_argument("--split", default="dev")
    p.set_defaults(fn=_cmd_verify)

    p = sub.add_parser("compare", parents=[common])
    p.add_argument("report_a"); p.add_argument("report_b")
    p.add_argument("--out", default=None)
    p.set_defaults(fn=_cmd_compare)

    args = ap.parse_args(argv)
    from app.eval.review import ReviewRefused
    try:
        return args.fn(args)
    except (OutputRefused, ReviewRefused) as e:
        # Fixed sentences by construction (outputs.py, review.py): no path,
        # no value, no traceback -- this stderr is read by agents. A
        # ProtectedRootsError (a broken roots file) is a ReviewRefused.
        print(f"ERROR: output refused: {e}", file=sys.stderr)
        return 1
    except SaltMissing as e:
        # Fixed text (anon.py). Refused, not minted: see ensure_salt.
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except RunnerError as e:
        # A deliberate message, safe by construction (app/eval/errors.py).
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except (ValidationError, json.JSONDecodeError, UnicodeDecodeError,
            OSError) as e:
        # An INPUT file that is missing, unreadable or not what this command
        # reads. Never str(e): a pydantic ValidationError quotes the
        # offending input_value, so `summary <a gold file>` used to print
        # the head and tail of client data; an OSError's text is the path.
        # The type name alone. ValueError is deliberately NOT caught: the
        # intentional messages (mixed configs, ...) must survive.
        print(f"ERROR: could not read or parse an input file "
              f"({type(e).__name__})", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 -- the last resort, by design
        # Anything else (PyMuPDF's FileDataError quoting the path, a
        # ValueError quoting a sheet title, ...) is reported by TYPE only:
        # this stderr is read by agents, and a library's text can be client
        # data. KeyboardInterrupt/SystemExit are not Exceptions and pass.
        print(f"ERROR: {args.cmd} failed ({type(e).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
