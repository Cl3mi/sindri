import fitz
import pytest

from app.models import Characteristic
from app.pipeline import balloon_style as bs
from app.pipeline.ballooned_pdf import render_ballooned_pdf


def _row(pos, box, balloon):
    c = Characteristic(pos=pos)
    c.target_region = box
    c.balloon_xy = balloon
    return c


def test_render_ballooned_pdf_adds_drawings_and_leaves_source_untouched(sample_pdf, tmp_path):
    before = fitz.open(sample_pdf)
    n_before = len(before[0].get_drawings())
    src_bytes_before = sample_pdf.read_bytes()
    before.close()

    rows = [_row(1, (300, 300, 380, 330), (200, 200)),
            _row(2, (600, 400, 680, 430), (500, 320))]
    out = tmp_path / "ballooned.pdf"
    render_ballooned_pdf(sample_pdf, rows, dpi=300, out_path=out)

    assert out.exists()
    after = fitz.open(out)
    assert len(after[0].get_drawings()) > n_before
    text = after[0].get_text()
    assert "1" in text and "2" in text
    after.close()

    assert sample_pdf.read_bytes() == src_bytes_before


def test_render_ballooned_pdf_skips_rows_without_geometry(sample_pdf, tmp_path):
    rows = [Characteristic(pos=1)]
    out = tmp_path / "b.pdf"
    render_ballooned_pdf(sample_pdf, rows, dpi=300, out_path=out)
    assert out.exists()


def _blank(tmp_path, w_pt, h_pt, name):
    doc = fitz.open()
    doc.new_page(width=w_pt, height=h_pt)
    p = tmp_path / name
    doc.save(p)
    doc.close()
    return p


def _drawn(out):
    doc = fitz.open(out)
    drawings, words = doc[0].get_drawings(), doc[0].get_text("words")
    doc.close()
    return drawings, words


@pytest.mark.parametrize("w,h", [(595.28, 841.89), (1683.78, 2383.94)])
def test_strokes_and_radius_follow_the_page_style(tmp_path, w, h):
    """Feedback round 1 (F2): thicker strokes, proportional on every format."""
    src = _blank(tmp_path, w, h, "blank.pdf")
    s = 300 / 72.0
    row = _row(12, (400 * s, 400 * s, 460 * s, 420 * s), (300 * s, 300 * s))
    out = tmp_path / "out.pdf"
    render_ballooned_pdf(src, [row], dpi=300, out_path=out)
    style = bs.style_for_page(min(w, h))
    drawings, _ = _drawn(out)
    widths = sorted(round(d["width"], 3) for d in drawings)
    assert widths == sorted([round(style.leader_pt, 3), round(style.circle_pt, 3)])
    circle = max(drawings, key=lambda d: d["width"])
    assert circle["rect"].width == pytest.approx(2 * style.radius_pt, abs=0.5)


@pytest.mark.parametrize("short", [841.89, 1683.78])
@pytest.mark.parametrize("label", ["7", "47", "147"])
def test_the_number_is_centred_in_its_circle_at_the_pages_font_size(
        tmp_path, short, label):
    """The old fixed -5/+4 offset sat visibly off for 7 and 147 and a scaled
    font would have made it worse. The new placement is exact in x, so the
    tolerance is tight."""
    src = _blank(tmp_path, short, short * 1.414, "blank.pdf")
    s = 300 / 72.0
    row = _row(int(label), (400 * s, 400 * s, 460 * s, 420 * s),
               (300 * s, 300 * s))
    out = tmp_path / "out.pdf"
    render_ballooned_pdf(src, [row], dpi=300, out_path=out)
    doc = fitz.open(out)
    page = doc[0]
    words = [w for w in page.get_text("words") if w[4] == label]
    spans = [sp for b in page.get_text("dict")["blocks"] if b["type"] == 0
             for ln in b["lines"] for sp in ln["spans"] if sp["text"] == label]
    doc.close()
    (x0, y0, x1, y1, *_), = words
    assert (x0 + x1) / 2 == pytest.approx(300, abs=0.3)
    assert (y0 + y1) / 2 == pytest.approx(300, abs=2.0)
    (span,) = spans
    assert span["size"] == pytest.approx(bs.style_for_page(short).font_pt, abs=0.01)
