"""PaddleOCR as an experimental CPU reader, selected with OCR_BACKEND=paddle.

Tesseract on the grading frontend's scan tool was judged near unusable on real
drawings (operator, 2026-12-03). This swaps only the reader: same
`read_region(image) -> OcrResult` contract, so rotation search, parsing and the
review flags downstream are untouched. Unlike TesseractBackend there is no
character whitelist -- PP-OCR has no equivalent, and the first question is how
it reads unconstrained.

`paddleocr` is imported on the first read, never at module scope: the main
image does not ship it and app.pipeline.ocr is imported on every host.
"""
import math
import os
import sys
import traceback

import numpy as np
from PIL import Image

from app.pipeline.ocr.base import OcrResult


_DIAMETER_SIGNS = str.maketrans({"\u2205": "Ø", "\u2300": "Ø"})


def _build_engine():
    """PaddleOCR 3.x pipeline with the document-level helpers off: a scan
    rectangle is already a tight crop, and unwarping/orientation passes cost
    seconds on CPU for nothing here (rotation is searched by rotation_read)."""
    from paddleocr import PaddleOCR
    return PaddleOCR(
        lang=os.getenv("PADDLE_OCR_LANG", "en"),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        # Paddle 3.3's default oneDNN CPU path raises on every predict() here
        # (`ConvertPirAttribute2RuntimeAttribute not support
        # [pir::ArrayAttribute<pir::DoubleAttribute>]`), which the scan tool
        # reported as an empty read. False selects the plain executor.
        enable_mkldnn=False,
    )


def _reading_order(boxes, texts, scores):
    """Top-to-bottom, then left-to-right. Boxes whose vertical centres lie
    within half a box height share a line. A stacked tolerance has to read
    nominal first or the parser assigns the tolerances to the wrong columns."""
    items = []
    for (x0, y0, x1, y1), t, s in zip(boxes, texts, scores):
        items.append([(y0 + y1) / 2.0, max(1.0, y1 - y0), x0, t, s])
    items.sort(key=lambda i: i[0])
    lines, cur = [], []
    for it in items:
        if cur and abs(it[0] - cur[0][0]) <= cur[0][1] / 2.0:
            cur.append(it)
        else:
            if cur:
                lines.append(cur)
            cur = [it]
    if cur:
        lines.append(cur)
    out = []
    for line in lines:
        out.extend(sorted(line, key=lambda i: i[2]))
    return [(i[3], i[4]) for i in out]


class PaddleBackend:
    def __init__(self, engine=None):
        self._engine = engine

    def _predict(self, image: Image.Image):
        """One engine call, shared by read_region and detect_lines so the two
        can never disagree about what Paddle saw. Returns (size, n_detected,
        raw, kept): raw is every (text, score) as detected, for the debug
        switch; kept is [(box, text, score)] for the non-empty lines, text with
        the diameter look-alikes mapped. Raises like read_region."""
        if self._engine is None:
            self._engine = _build_engine()
        rgb = image.convert("RGB")
        arr = np.asarray(rgb)
        try:
            results = self._engine.predict(arr)
        except Exception as e:
            # rotation_read turns any backend exception into an empty read, so
            # without this a Paddle that raises is indistinguishable from one
            # that finds no text: a 200 and an empty row (2026-12-03). Log it
            # here, then re-raise to keep that contract.
            print(f"[sindri.ocr] paddle predict FAILED: {type(e).__name__}: {e}",
                  file=sys.stderr, flush=True)
            traceback.print_exc()
            raise
        page = results[0] if results else {}
        texts = list(page.get("rec_texts", []))
        scores = list(page.get("rec_scores", []))
        boxes = list(page.get("rec_boxes", []))
        kept = []
        for b, t, s in zip(boxes, texts, scores):
            t = t.strip()
            if t:
                # Raw box values: read_region orders by them, and truncating
                # here could move a line across its grouping boundary.
                x0, y0, x1, y1 = b
                # PP-OCR reads a printed Ø as U+2205 (empty set) or U+2300
                # (diameter sign); parser.py only knows Ø, so those rows
                # parsed as Distance.
                kept.append(((x0, y0, x1, y1), t.translate(_DIAMETER_SIGNS),
                             float(s)))
        return rgb.size, len(texts), list(zip(texts, scores)), kept

    def detect_lines(self, image: Image.Image):
        """Per-line (box, text, score) in the image's pixel frame: what arm A2's
        two-pass read uses to find the callout's own lines in a padded window.
        Scores may be NaN; consumers must guard (CLAUDE.md §5)."""
        return [(tuple(int(v) for v in b), t, s)
                for b, t, s in self._predict(image)[3]]

    def read_region(self, image: Image.Image) -> OcrResult:
        (w, h), n_detected, raw, kept = self._predict(image)
        # Counts and sizes only: the text is client data. SINDRI_PADDLE_DEBUG
        # is the operator's switch for seeing it on their own terminal.
        print(f"[sindri.ocr] paddle read {w}x{h}: {len(kept)} text(s)"
              f" of {n_detected} detected", file=sys.stderr, flush=True)
        if os.getenv("SINDRI_PADDLE_DEBUG"):
            print(f"[sindri.ocr] paddle raw: {raw!r}",
                  file=sys.stderr, flush=True)
        if not kept:
            return OcrResult(text="", confidence=0.0)
        ordered = _reading_order([k[0] for k in kept], [k[1] for k in kept],
                                 [k[2] for k in kept])
        # A NaN score would dodge review.LOW_CONF's `<` and ship silently
        # (CLAUDE.md §5), so it counts as 0 rather than propagating.
        confs = [0.0 if not math.isfinite(float(s)) else min(1.0, max(0.0, float(s)))
                 for _, s in ordered]
        text = " ".join(t for t, _ in ordered)
        return OcrResult(text=text,
                         confidence=sum(confs) / len(confs))
