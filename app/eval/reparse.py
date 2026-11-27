"""Bounded-gain estimate for a parser change, computed from prediction dumps
already on disk — no GPU.

Dumps store `raw_text`, so `app.pipeline.parser.parse_value` can be re-run over
them offline and the result compared against gold. That turns "would this parser
change help?" from a 9 h GPU arm into a CPU second, which is the whole reason
the 52 misparse rows are worth looking at at all.

This is the ONE place the eval package reaches into the pipeline on purpose, and
it imports only light modules, so the CPU-only score path stays free of the model
stack (cv2, numpy, torch, render, detect, extract): `parser` (the thing under
test), `conventions` (which column rules a dump was parsed with),
`policy_rules` (`no_tolerance`, to count rows a convention unflags; it imports
only `models` and `parser`) and `tolerance_standard` (title-block coverage).
All are stdlib + pydantic models. The hint mapping is duplicated rather than
imported from `extract` for the same reason; the equality test in
tests/eval/test_reparse.py fails if the two diverge, and the `identical` count
below fails if the reconstruction is wrong for any other reason.

Read `identical == n_pairs` as the gate: with an UNMODIFIED parser every stored
field must be reproducible, because that is where the stored fields came from.
Once a candidate parser edit is in place `identical` drops by design, and
`would_fix - would_break` is the bound on what that edit is worth."""
from typing import Dict, List

from app.eval.normalize import char_type_equal, values_equal
from app.eval import vocab_probe
from app.eval.report import is_char_type_only, scorer_side
from app.pipeline import conventions as conv
from app.pipeline.parser import _GDT_SYMBOLS, parse_value
from app.pipeline.policy_rules import FLAG_RULES
from app.pipeline.tolerance_standard import find_standard

# Copy of extract._HINTS: detector kind -> parser hint. Duplicated so this
# module never imports extract (which pulls in render/detect/ocr); the equality
# test in tests/eval/test_reparse.py is what stops the copy from drifting.
_HINTS = {"material": "material", "note": "note", "gdt": "gdt",
          "theoretical": "theoretical"}

_FIELDS = ("nominal", "upper_tol", "lower_tol")


def gdt_symbol_recognised(raw_text: str) -> bool:
    """Whether `parser._gdt_type` would find a GD&T symbol in this text. When it
    does not, it returns Flatness anyway -- so a gdt char_type is either READ
    or GUESSED, and this is the one test that tells them apart. Shared with
    app.eval.review so the worksheet and the count agree row for row."""
    text = (raw_text or "").replace("\n", " ")
    return any(sym in text for sym in _GDT_SYMBOLS)


def _dump_conventions(dump) -> tuple:
    """The conventions a dump was parsed with: recorded since 2026-11-27, and
    BASELINE by definition for every dump before (conventions.BASELINE)."""
    return tuple((dump.config.extra or {}).get("conventions", conv.BASELINE))


def _fresh(p, names):
    c = parse_value(p.raw_text or "", hint=_HINTS.get(p.kind or "", ""),
                    conventions=names)
    c.kind = p.kind      # policy_rules.no_tolerance reads the detector kind
    return c


def _matches_gold(c, gold) -> bool:
    """Same verdict score._compare_fields reaches, expressed as a bool."""
    if gold.char_type and not char_type_equal(c.char_type, gold.char_type):
        return False
    return all(values_equal(getattr(c, f), getattr(gold, f)) for f in _FIELDS)


def _same_parse(a, b) -> bool:
    return (a.char_type == b.char_type
            and all(getattr(a, f) == getattr(b, f) for f in _FIELDS))


def _bump(d: Dict, k: str) -> None:
    d[k] = d.get(k, 0) + 1


def _probe_row(probe: Dict, transcription: str, label: str, side: str) -> None:
    _bump(probe["transcription_glyphs"],
          vocab_probe.signature(vocab_probe.glyph_set(transcription)))
    _bump(probe["transcription_words"], vocab_probe.signature(
        vocab_probe.word_set(transcription, vocab_probe.TRANSCRIPTION_WORDS)))
    _bump(probe["transcription_prefix"],
          vocab_probe.prefix_signature(transcription))
    _bump(probe["label_words_by_scorer"].setdefault(side, {}),
          vocab_probe.signature(
              vocab_probe.word_set(label, vocab_probe.LABEL_WORDS)))
    probe["unlisted_symbol_rows"] += int(
        vocab_probe.has_unlisted_symbol(transcription))


_STATS = ("touched", "would_fix", "would_break",
          "unflagged_correct", "unflagged_wrong")


def _conventions_breakdown(pairs) -> Dict:
    """Each ACTIVE rule priced ALONE on top of BASELINE, plus "all". Both sides
    are FRESH parses, so a dump's older parser drift cannot leak into a rule's
    count. `unflagged_wrong` is the damage counter: a row no_tolerance flagged
    under BASELINE that the rule unflags and that is then wrong ships silently.
    Keys are namespaced so a committed digest never carries a bare field name
    (CLAUDE.md §5, the digest-key trap)."""
    no_tol = FLAG_RULES["no_tolerance"]
    arms = [(r, tuple(conv.BASELINE) + (r,)) for r in conv.ACTIVE]
    arms.append(("all", tuple(conv.ACTIVE)))
    out = {f"conventions:{name}:{s}": 0 for name, _ in arms for s in _STATS}
    for p, g in pairs:
        base = _fresh(p, conv.BASELINE)
        base_right = _matches_gold(base, g)
        for name, names in arms:
            new = _fresh(p, names)
            if _same_parse(base, new):
                continue
            k = f"conventions:{name}:"
            out[k + "touched"] += 1
            new_right = _matches_gold(new, g)
            if new_right and not base_right:
                out[k + "would_fix"] += 1
            elif base_right and not new_right:
                out[k + "would_break"] += 1
            if no_tol(base) and not no_tol(new):
                out[k + ("unflagged_correct" if new_right
                         else "unflagged_wrong")] += 1
    return out


def reparse_report(dumps: Dict, golds: Dict, scores: List) -> Dict:
    """Counts only — never a value — over every matched pair in `scores`.

    would_fix / would_break are the two directions that matter: a parser change
    is worth shipping when it flips wrong rows to right without flipping right
    rows to wrong, and the second number is the one a cost-only reading of the
    first would miss."""
    out = {"n_pairs": 0, "identical": 0, "would_fix": 0, "would_break": 0,
           "still_wrong": 0, "still_correct": 0}
    # parser._gdt_type falls back to Flatness when it recognises no symbol, so
    # a gdt char_type is either READ or GUESSED. On the rows wrong in char_type
    # alone that split routes the fix: a guessed type points at the read or the
    # parser, a read one that still disagrees points at the scorer's vocabulary.
    gdt = {"n": 0, "symbol_recognised": 0, "parser_defaulted": 0}
    # Closed-vocabulary probe (vocab_probe): which LISTED glyphs and ISO 1101
    # words occur, as per-row sets, so co-occurrence survives. Label words are
    # split by how the scorer reads the label today. Nothing outside the lists
    # can reach this output; unlisted symbols are only counted.
    probe = {"transcription_glyphs": {}, "transcription_words": {},
             "transcription_prefix": {}, "label_words_by_scorer": {},
             "unlisted_symbol_rows": 0}
    gdt["probe"] = probe
    # The same signatures per row, keyed by the review deck's id (document,
    # then balloon, exactly as review.collect_gdt_rows numbers them), so each
    # can be read beside the operator's answer for that row in the tally.
    by_row = []
    matched = []
    out["gdt_char_type_only"] = gdt
    for score in scores:
        dump, gold = dumps[score.doc_id], golds[score.doc_id]
        names = _dump_conventions(dump)
        preds = {c.pos: c for c in dump.result.characteristics}
        gold_by_num = {g.balloon: g for g in gold.characteristics}
        for pair in score.pairs:
            p = preds.get(pair.pred_pos)
            g = gold_by_num.get(pair.gold_balloon)
            if p is None or g is None:
                continue
            out["n_pairs"] += 1
            matched.append((p, g))
            if p.kind == "gdt" and is_char_type_only(pair):
                gdt["n"] += 1
                if gdt_symbol_recognised(p.raw_text):
                    gdt["symbol_recognised"] += 1
                else:
                    gdt["parser_defaulted"] += 1
                _probe_row(probe, p.raw_text or "", g.char_type or "",
                           scorer_side(pair))
                by_row.append((score.doc_id, g.balloon, {
                    "prefix": vocab_probe.prefix_signature(p.raw_text or ""),
                    "glyphs": vocab_probe.signature(
                        vocab_probe.glyph_set(p.raw_text or "")),
                    "label_words": vocab_probe.signature(vocab_probe.word_set(
                        g.char_type or "", vocab_probe.LABEL_WORDS)),
                    "scorer": scorer_side(pair)}, pair))
            fresh = _fresh(p, names)
            if _same_parse(fresh, p):
                out["identical"] += 1
            was_right = pair.fields_correct
            now_right = _matches_gold(fresh, g)
            if was_right and not now_right:
                outcome = "would_break"
            elif not was_right and now_right:
                outcome = "would_fix"
            elif was_right:
                outcome = "still_correct"
            else:
                outcome = "still_wrong"
            out[outcome] += 1
            if by_row and by_row[-1][3] is pair:
                # A fix pays only on a silent error (r3-tallpad), so the row
                # carries its bucket beside what the reparse does to it.
                by_row[-1][2].update(outcome=outcome, taxonomy=pair.taxonomy)
    by_row.sort(key=lambda t: (t[0], t[1]))
    gdt["rows"] = {f"g{i}": sig for i, (_, _, sig, _) in enumerate(by_row, 1)}
    out["conventions"] = _conventions_breakdown(matched)
    # Counts only. A dump with no title block says nothing about the drawing,
    # so it is not_measured, never not_found (CLAUDE.md §4: defaults must not lie).
    cov = {"found": 0, "not_found": 0, "not_measured": 0}
    for score in scores:
        tb = dumps[score.doc_id].result.title_block
        if not tb:
            cov["not_measured"] += 1
        elif find_standard(tb):
            cov["found"] += 1
        else:
            cov["not_found"] += 1
    out["general_tolerance_standard"] = cov
    return out
