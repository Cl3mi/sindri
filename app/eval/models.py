"""Versioned schemas for the eval harness. Everything that is written to disk
(gold docs, prediction dumps, scores, reports) lives here and carries
`schema_version` so old artifacts are rejected loudly, never misread.

Geometry convention: ALL positions/boxes in these models are PDF points
(dpi-independent). Conversion from render pixels happens exactly once, in
`app.eval.dump.to_points`.
"""
import hashlib
import json
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, field_validator, model_serializer

from app.models import ExtractionResult

SCHEMA_VERSION = 1


class _Versioned(BaseModel):
    schema_version: int = SCHEMA_VERSION

    @field_validator("schema_version")
    @classmethod
    def _check_version(cls, v):
        if v != SCHEMA_VERSION:
            raise ValueError(
                f"unsupported schema_version {v} (this code reads {SCHEMA_VERSION})")
        return v


class GoldCharacteristic(BaseModel):
    balloon: int                                # client's balloon number
    # None when the balloon could not be located on the page. The row is still
    # gold — it is matched on value instead of geometry (see MatchParams.mode).
    position_pt: Optional[Tuple[float, float]] = None
    char_type: str = ""
    nominal: str = ""
    upper_tol: str = ""
    lower_tol: str = ""
    raw: str = ""                               # optional free-text from Excel
    # "dimension" (measurable, ballooned) or "note" (verbal requirement, never
    # ballooned). ~14% of the delivered rows are notes; scoring them as missed
    # callouts would let note text dominate the review-cost metric.
    kind: str = "dimension"


class GoldDoc(_Versioned):
    doc_id: str
    pdf: str
    excel: str
    page_rect: Tuple[float, float, float, float]   # PDF points
    characteristics: List[GoldCharacteristic] = []
    is_variant: bool = False
    provenance: Dict = {}    # join stats, balloon-recovery stats — NOT hashed

    def gold_hash(self) -> str:
        """Content hash of everything that affects scoring (provenance excluded)."""
        payload = self.model_dump(exclude={"provenance"})
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


class RunConfig(BaseModel):
    """Fingerprint of what produced a prediction dump — captured at predict
    time on the GPU box, never reconstructed later."""
    model_id: str = ""
    dpi: int = 300
    git_sha: str = "unknown"
    prompt_sha256: str = "unavailable"
    extra: Dict = {}          # tuned knobs, few-shot bank id, adapter id, ...


class PredictionDump(_Versioned):
    doc_id: str
    config: RunConfig
    scale: float                                   # render pixels per PDF point
    page_rect: Tuple[float, float, float, float]
    result: ExtractionResult


class ReviewCostWeights(BaseModel):
    """Handoff §4: w_miss >> w_escaped > w_false > w_flag. Replace defaults with
    client-sourced estimates in Task 13; reports embed the weights used."""
    miss: float = 10.0
    escaped: float = 5.0
    false: float = 2.0
    flag: float = 1.0


class MatchParams(BaseModel):
    # extra="forbid": a mistyped knob must not be silently dropped — it would
    # change scoring while still comparing "equal" in the comparability guard.
    model_config = {"extra": "forbid"}

    max_geo_frac: float = 0.10        # match gate: center distance / page diagonal
    value_bonus: float = 0.35         # cost reduction when nominals agree
    misplaced_frac: float = 0.04      # matched farther than this → tagged misplaced
    # "geometry" needs gold balloon positions. "value" is the fallback for
    # documents where they could not be recovered: pairs on value similarity
    # alone, so a misread still scores as one wrong row rather than a miss plus
    # a false detection. Part of the comparability guard — runs scored with
    # different modes refuse to compare.
    mode: str = "geometry"
    value_sim_min: float = 0.6        # value mode: minimum similarity to pair
    # Which gold rows the headline metric covers. Verbal requirements were
    # never ballooned, so charging them as missed callouts would let note text
    # dominate. Part of the comparability guard — a run scored over a different
    # scope refuses to compare.
    score_kinds: Tuple[str, ...] = ("dimension",)
    # Gold balloon positions are CV-recovered from the STAMPED drawings while
    # predictions come from the CLEAN originals, and on 14 of 20 dev documents
    # those two pages have different extents. This maps gold positions into the
    # dump's page space before matching:
    #   "none"   leave gold as-is (the default; every existing report is this)
    #   "scale"  affine, as if the stamped sheet is a scaled-to-fit export
    #   "center" translate, as if the stamped sheet only adds margin
    # It lives in MatchParams deliberately: it changes what a match MEANS, so the
    # comparability guard must refuse a reconciled run against an unreconciled
    # one instead of reporting the difference as an improvement.
    reconcile_frames: str = "none"
    # How prediction/gold pairs are assigned once candidate costs are known.
    #   "greedy"           consume cheapest pairs in order (the default, and what
    #                      every report has ever used)
    #   "max_cardinality"  greedy, then augment so no gold row is stranded merely
    #                      because its only in-gate prediction went to a neighbour
    #
    # Greedy is genuinely not maximum-cardinality and does strand rows. But
    # max_cardinality is a DIAGNOSTIC, not an upgrade: measured on the dev split it
    # recovered 26 misses while destroying 27 correct pairings, dropped field
    # accuracy on matched rows from 36.4% to 25.4%, and raised misplaced pairs from
    # 80 to 126. It maximises pairings, not TRUE pairings, so recall rises
    # mechanically. Its value is what that proves: if stealing a prediction from
    # one gold row to give its neighbour breaks a correct pair, then the contended
    # misses are one detection covering two callouts -- a merge_adjacent problem no
    # matcher can fix.
    #
    # Recorded here because switching changes every score while leaving no other
    # trace in the file; an old report would otherwise look worse for no stated
    # reason.
    assignment: str = "greedy"


class MatchedPair(BaseModel):
    gold_balloon: int
    pred_pos: int
    distance_frac: float
    fields_correct: bool
    field_errors: List[str] = []      # e.g. ["nominal: '20'!='28'"]
    flagged: bool = False
    taxonomy: str = ""                # correct|flagged_correct|flagged_error|
                                      # escaped_error (+ cause/misplaced tags in notes)
    notes: List[str] = []
    # Height of the prediction box in RENDER PIXELS -- what the reader actually
    # saw. Pixels, not points: `_prep_crop`, `_MIN_CROP_H` and `_MAX_UPSCALE` all
    # work in pixels, Qwen's patch factor of 28 is a pixel floor, and a
    # render-clamped sheet draws the same callout at fewer pixels -- which is
    # precisely the effect the crop-resolution knobs would target.
    #
    # None, not 0: pairs written before this field would otherwise all land in
    # the `<28` bucket and invent the exact signal the aggregate exists to
    # detect. Re-score to fill it in.
    pred_box_h_px: Optional[float] = None
    # The detector kind of the matched prediction, so a height band can be read
    # for its COMPOSITION. Two bands are unexplained and both hypotheses are
    # about kind: >=200 px is context-insensitive, which is what a `gdt` or
    # `note` box on its own prompt would look like, and 80-120 px is the worst
    # band on the page, which matters differently if it is all `dimension`.
    # None for pairs written before the field -- never "" or "dimension", which
    # would invent a composition the run never recorded.
    pred_kind: Optional[str] = None


class DocScore(_Versioned):
    doc_id: str
    gold_hash: str
    n_gold: int
    n_pred: int
    pairs: List[MatchedPair] = []
    missed_balloons: List[int] = []
    false_positions: List[int] = []   # pred.pos of unmatched predictions
    counts: Dict[str, int] = {}       # taxonomy histogram
    excluded_by_kind: int = 0         # gold rows outside MatchParams.score_kinds
    # Resolution this document was actually rendered at. render.py clamps dpi
    # to an 80 MP budget on large-format sheets, so this can sit below
    # config.dpi — and "did the misses cluster on the clamped drawings?" cannot
    # be answered without it. 0.0 in reports written before this field existed.
    effective_dpi: float = 0.0
    # Predictions by detector kind, and which of them went unmatched. Gold is
    # filtered to MatchParams.score_kinds; predictions are not, so a correctly
    # detected surface finish or note is charged as a false detection. These two
    # make that inflation measurable instead of assumed.
    pred_kinds: Dict[str, int] = {}
    false_kinds: Dict[str, int] = {}
    # Of the predictions that DID match in-scope gold, their detector kinds.
    # normalize._DIMENSION_WORDS keeps GD&T and surface characteristics inside
    # score_kinds on the gold side, so a non-"dimension" kind appearing here is
    # a prediction that filtering to score_kinds would turn into a miss (w=10)
    # from a false detection (w=2). pred_kinds[k] == matched_kinds[k] +
    # false_kinds[k] for every k, which is what makes this checkable.
    matched_kinds: Dict[str, int] = {}
    # Why each gold row was missed. "missed" alone cannot distinguish detection
    # finding nothing from detection finding something the matcher spent on a
    # neighbour, and those route to different Rung 1 knobs. The three partition
    # counts["missed"] exactly.
    #   contended: a prediction sits inside max_geo_frac but paired elsewhere
    #              -> merge_adjacent / dedupe collapsed sibling callouts
    #   isolated:  no prediction inside the gate -> tile size / overlap / conf
    #   unlocated: gold row has no recovered balloon position, so no detection
    #              change can ever match it -> balloon recovery, not detection
    missed_contended: int = 0
    missed_isolated: int = 0
    missed_unlocated: int = 0
    # The DENOMINATOR missed_unlocated was always missing. Without it nobody can
    # tell a handicap the value-matching path absorbs from dead weight charged at
    # w=10 -- and 201 of 2489 scored gold rows corpus-wide (8.1%) have no
    # position, against 3.5% on dev and 10.6% on test.
    #
    # None, not 0. Every report written before this field would otherwise claim
    # "no unlocated gold" while carrying a non-zero missed_unlocated, which
    # makes the derived `unlocated_carried` NEGATIVE -- and a plausible-looking
    # 0 on historical data is the exact defect DocScore.frame_origin_frac
    # exists to prevent. Re-score to fill it in.
    n_gold_unlocated: Optional[int] = None
    # Why each false detection is false -- the sibling of missed_diagnosis,
    # and like it a partition: the categories sum to counts["false_detection"].
    # First matching category wins, in this order:
    #   empty_read              the read produced no text at all
    #   inside_matched          >= 50% of its box inside a matched box, or the
    #                           reverse: a fragment or duplicate of a match
    #   same_value_as_matched   same nominal as a matched prediction within the
    #                           match gate: one callout read twice
    #   near_matched_gold       inside the gate of gold that paired elsewhere
    #   near_missed_gold        inside the gate of gold nothing paired with
    #   far_numeric              nothing gold nearby, but it parsed a nominal:
    #                           unballooned real dimension, table or title text
    #   far_other               nothing gold nearby, no nominal
    # None = NOT MEASURED (reports written before the field). Re-score.
    false_diagnosis: Optional[Dict[str, int]] = None
    false_diagnosis_by_kind: Optional[Dict[str, Dict[str, int]]] = None
    # Matched rows where the pipeline produced NO tolerance and gold has one
    # (score._failure_modes tagged missing:upper_tol / missing:lower_tol), and
    # how many DISTINCT gold (upper, lower) pairs those rows use in THIS
    # document.
    #
    # The ratio is the whole point, and it decides whether the biggest failure
    # bucket is winnable at all. A general tolerance from an ISO 2768 table in
    # the title block is one symmetric pair repeated across many rows, and no
    # reader looking at a callout crop can ever produce it -- those rows are
    # unwinnable by any prompt or detector. A tolerance printed beside each
    # callout varies row to row, and the pipeline producing nothing for it means
    # the box clipped it off, which IS fixable. rows=30/distinct=2 and
    # rows=30/distinct=28 are the same count and opposite conclusions.
    #
    # Cardinality only, never a value: a count of distinct tolerances says
    # nothing about what they are.
    # None = NOT MEASURED (any DocScore written before these fields existed).
    dropped_tol_rows: Optional[int] = None
    dropped_tol_distinct: Optional[int] = None
    # False detections the pipeline left UNFLAGGED: phantom values delivered
    # without a reviewer being asked. auto_accept.precision counts matched rows
    # only, so without this an unflagged phantom is invisible to the one ratio
    # the client cares about most (precision over recall, 2026-10-05).
    # None = NOT MEASURED (scored before this field existed).
    false_unflagged: Optional[int] = None
    # Disagreement between gold.page_rect and dump.page_rect, as a fraction of the
    # gold page diagonal. score_doc places predictions with the dump's frame and
    # the match gate with the gold's, and gold geometry is CV-recovered from the
    # ballooned drawing while predictions come from the clean original, so the two
    # can genuinely differ. Split because they bite by different mechanisms and
    # both are damaging:
    #   origin: to_points offsets every prediction by page_rect[:2], so a
    #           disagreement translates all of them bodily out of the gate
    #   extent: to_points ignores width/height, but a different page SIZE means
    #           gold points and prediction points span different coordinate
    #           ranges -- the same feature lands at a different number
    # None = NOT MEASURED, which is what any DocScore written before these fields
    # existed carries. Defaulting them to 0.0 would make a stale report answer
    # "every frame agrees" for a run where 14 of 20 disagree -- the same confident
    # wrong answer that effective_dpi's unknown_dpi bucket exists to prevent, and
    # it fooled this author once already. 0.0 means measured and agreeing.
    frame_origin_frac: Optional[float] = None
    frame_extent_frac: Optional[float] = None
    # Detect-tile parse outcomes copied from the dump (D1). None = the dump
    # predates the telemetry; a zero dict would claim "no tile was truncated".
    detect_stats: Optional[Dict[str, int]] = None
    review_cost: float = 0.0
    recall: float = 0.0
    precision: float = 0.0
    escaped_rate: float = 0.0


class RunReport(_Versioned):
    # The overwrite marker (H1, 2026-10-23): `score --out` may replace an
    # existing file only if it is a previous run report, judged by
    # `review._carries_marker`, which peeks at the opening bytes for
    # `{"kind": "run-report"` and never parses a large report. So it must
    # SERIALISE first -- see `_kind_first` -- or the marker is never found.
    # Defaulted, so every report written before it still loads (and simply
    # cannot be overwritten); SCHEMA_VERSION stays 1 because nothing about
    # reading a report changed. A Literal, not a str: a file labelled as
    # another kind (a grade report) is rejected loudly, never misread.
    kind: Literal["run-report"] = "run-report"
    run_name: str
    config: RunConfig
    weights: ReviewCostWeights
    match_params: MatchParams
    splits_hash: str = ""
    split_used: str = ""              # "dev" | "test" | "all"
    # Page ceiling the corpus was filtered to, or None for "every document".
    # None means UNFILTERED, not 1: every report written before this field
    # existed scored whatever the split held, and a default of 1 would claim
    # those runs excluded multi-sheet drawings when they did not.
    max_pages: Optional[int] = None
    # True when render-clamped (oversized) sheets were excluded as out of
    # scope. False means every document was scored, which is what every report
    # written before this field existed did — so False never over-claims.
    exclude_clamped: bool = False
    # Split members that had no prediction dump. 0 means measured-and-complete;
    # None means a report written before the check existed, which is every
    # report in the campaign. A default of 0 would claim those runs were
    # verified complete when nothing looked -- the same lie
    # DocScore.frame_origin_frac exists to prevent.
    missing_dumps: Optional[int] = None
    # Set when `score --reapply-policy` re-parsed raw_text with today's parser,
    # re-derived the review flags, and applied today's ACTIVE flag/drop rules
    # to the dumps before scoring. The number is DERIVED from older dumps --
    # exactly, since every step is post-read -- and must be quoted as derived
    # until a predict run on current code confirms it. None = scored as
    # predicted, which is every report written before this field.
    reapplied_policy: Optional[Dict] = None
    doc_scores: List[DocScore] = []
    mean_review_cost: float = 0.0
    micro_recall: float = 0.0
    micro_precision: float = 0.0
    escaped_rate: float = 0.0
    taxonomy: Dict[str, int] = {}

    @model_serializer(mode="wrap")
    def _kind_first(self, handler):
        # Pydantic orders a subclass's fields AFTER its base's, and
        # `schema_version` is declared on `_Versioned`, so declaring `kind`
        # first is not enough: move it to the front of every dump (dict and
        # JSON alike) here.
        data = handler(self)
        if isinstance(data, dict) and "kind" in data:
            data = {"kind": data.pop("kind"), **data}
        return data
