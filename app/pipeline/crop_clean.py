"""Remove drawing lines and coloured ink from a READ crop (`crop_clean=lines`).

Registration: docs/plans/2026-12-13-crop-line-removal-registration.md. The
campaign's central finding is that the read's INPUT holds the remaining quality
(box framing -0.206 field_acc, crop pad 6 -> 24 +0.049). On these drawings the
ink competing with a callout inside its crop is BLACK -- dimension and extension
lines, hatching, part edges -- so a colour filter alone is a no-op. What tells a
line from text is length: a line runs far beyond one callout, a digit stroke or
a tolerance bar does not.

Pure and read-only: the caller's image is never mutated (it is a crop of the
page that `extract` keeps using for placement and views), and a crop with
nothing to remove comes back byte-identical.
"""
import math

import cv2
import numpy as np
from PIL import Image

# A stroke counts as a line from 2.5 box heights: a stacked tolerance or a GD&T
# frame is a few heights wide at most. The floor keeps a short box's own bars
# (tolerance, fraction, underline) safe when 2.5 h would be only ~30 px.
_LINE_FACTOR = 2.5
_LINE_FLOOR = 60
# max-min over RGB. Anti-aliased black on white stays within a few levels of
# grey; a printed colour (red centre line, blue stamp) is far above 40.
_CHROMA = 40
# Below this grey-level spread the crop is blank paper (or solid ink) and Otsu
# has no two classes to split -- it would invent a threshold inside the noise.
_MIN_CONTRAST = 32


def line_length(box_h_px) -> int:
    """L: the shortest straight run removed, in render px. Rounded UP, so a
    run is never treated as a line below 2.5 box heights."""
    return max(int(math.ceil(_LINE_FACTOR * float(box_h_px))), _LINE_FLOOR)


def _runs_at_least(mask: np.ndarray, length: int, horizontal: bool) -> np.ndarray:
    """Pixels of `mask` on a straight run of at least `length` px: an opening
    with a line kernel, written as erode + dilate with explicit anchors. With
    OpenCV's centred anchor an EVEN-length opening is shifted by one pixel and
    leaves one end pixel of every line behind; here erosion anchored at the
    run's start marks every x whose [x, x+L) is ink, and dilation anchored at
    the end paints that whole window back. The border counts as EMPTY, so a
    run is measured inside the crop only -- OpenCV's default erosion border
    counts as ink and would keep a short stroke that merely touches the edge."""
    h, w = mask.shape
    if (w if horizontal else h) < length:
        return np.zeros_like(mask)
    if horizontal:
        kernel, start, end = np.ones((1, length), np.uint8), (0, 0), (length - 1, 0)
    else:
        kernel, start, end = np.ones((length, 1), np.uint8), (0, 0), (0, length - 1)
    starts = cv2.erode(mask, kernel, anchor=start,
                       borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return cv2.dilate(starts, kernel, anchor=end,
                      borderType=cv2.BORDER_CONSTANT, borderValue=0)


def remove_lines(crop: Image.Image, box_h_px) -> Image.Image:
    """A copy of `crop` with long horizontal/vertical dark runs and coloured
    pixels painted white.

    `box_h_px` is the READ box's height before padding and upscaling, in render
    px -- the crop is cleaned at render resolution, so L means the same on the
    page whatever the upscale does afterwards."""
    rgb = np.asarray(crop.convert("RGB"))
    if rgb.size == 0:
        return crop.copy()
    chan = rgb.astype(np.int16)
    remove = (chan.max(axis=2) - chan.min(axis=2)) > _CHROMA

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if int(gray.max()) - int(gray.min()) >= _MIN_CONTRAST:
        # Otsu, as boxes.py binarises the page: the dark class is the ink.
        _, dark = cv2.threshold(gray, 0, 1,
                                cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    else:
        # No contrast: either blank paper (nothing to remove) or a crop that
        # is ink edge to edge, which is all line by any definition.
        dark = np.full(gray.shape, 1 if gray.mean() < 128 else 0, np.uint8)
    length = line_length(box_h_px)
    lines = (_runs_at_least(dark, length, True)
             | _runs_at_least(dark, length, False))
    remove |= lines.astype(bool)

    if not remove.any():
        return crop.copy()
    out = rgb.copy()
    out[remove] = 255
    cleaned = Image.fromarray(out)          # uint8 HxWx3 is RGB
    return cleaned if crop.mode == "RGB" else cleaned.convert(crop.mode)
