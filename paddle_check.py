#!/usr/bin/env python3
"""Does PaddleOCR work in THIS environment? One command, synthetic text only.

    .venv-paddle/bin/python paddle_check.py

Renders a few dimension strings the way a drawing prints them, reads each
through the same PaddleBackend the scan tool uses, and prints what was printed
vs what came back. It takes the drawing, the crop and the web app out of the
picture: if every line here is empty or an error, the problem is Paddle (the
install, the model, the CPU runtime), not the scan tool. Nothing here is client
data, so the output is safe to paste anywhere.
"""
import sys

from PIL import Image, ImageDraw, ImageFont

from app.pipeline.ocr.paddle_backend import PaddleBackend

SAMPLES = ["9.25 ±0.5", "R2 (2x)", "18 MIN", "Ø12 +0.1 0", "9.25 ±.5"]


def _font(size=34):
    for name in ("DejaVuSans.ttf", "LiberationSans-Regular.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _render(text: str) -> Image.Image:
    font = _font()
    im = Image.new("RGB", (420, 60), "white")
    ImageDraw.Draw(im).text((8, 10), text, fill="black", font=font)
    return im


def check(backend) -> list:
    rows = []
    for text in SAMPLES:
        row = {"printed": text, "read": None, "confidence": None, "error": None}
        try:
            r = backend.read_region(_render(text))
            row["read"], row["confidence"] = r.text, r.confidence
        except Exception as e:                       # report, never die: the point is to see it
            row["error"] = f"{type(e).__name__}: {e}"
        rows.append(row)
    return rows


def main() -> int:
    from app.pipeline.ocr.paddle_backend import _build_engine
    print("loading PaddleOCR (the first run downloads models) ...", file=sys.stderr)
    backend = PaddleBackend(engine=_build_engine())
    rows = check(backend)
    for r in rows:
        shown = r["error"] or f"{r['read']!r} (conf {r['confidence']:.2f})"
        print(f"{r['printed']!r:>16}  ->  {shown}")
    return 1 if any(r["error"] for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
