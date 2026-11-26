"""Synthetic feedback pages: OUR balloons drawn by the real exporter, then the
client's red markup added as annotations and red text, saved and reopened so
tests read the serialised form exactly like a returned file."""
import fitz
import openpyxl
import pytest
from openpyxl.styles import PatternFill

from app.models import Characteristic
from app.pipeline.ballooned_pdf import render_ballooned_pdf

RED = (1, 0, 0)
S = 300 / 72.0  # render_ballooned_pdf takes image-space pixels at 300 dpi


class PageBuilder:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self._balloons = []
        self._ops = []
        self._src_texts = []
        self._doc = None

    def balloon(self, pos, centre, box):
        """centre and box in PDF points."""
        self._balloons.append((pos, centre, box))
        return self

    def text(self, xy, s, color=RED, size=9):
        self._ops.append(("text", xy, s, color, size))
        return self

    def line(self, a, b, start_head=False, end_head=False, color=RED):
        self._ops.append(("line", a, b, start_head, end_head, color))
        return self

    def arrow(self, tail, head):
        return self.line(tail, head, end_head=True)

    def rect(self, r, color=RED):
        self._ops.append(("rect", r, color))
        return self

    def circle(self, r):
        self._ops.append(("circle", r))
        return self

    def source_text(self, xy, s, color=RED, size=9):
        """Text that is part of the ORIGINAL drawing (present before balloons
        and markup), e.g. a red note the drawing itself carries."""
        self._src_texts.append((xy, s, color, size))
        return self

    def blue_circle(self, centre, r, digit):
        """A circle in OUR blue with a number in it, of arbitrary radius --
        for look-alikes that are not our r=9 balloons."""
        self._ops.append(("blue_circle", centre, r, digit))
        return self

    def ink(self, strokes):
        self._ops.append(("ink", strokes))
        return self

    def _write_source(self, path):
        d = fitz.open()
        page = d.new_page(width=800, height=600)
        for xy, s, color, size in self._src_texts:
            page.insert_text(xy, s, fontsize=size, color=color)
        d.save(path)
        d.close()

    def save_original(self, path):
        """The clean drawing as the client received it: source text only."""
        self._write_source(path)
        return path

    def save(self, path):
        src = self.tmp / "src.pdf"
        self._write_source(src)
        rows = [Characteristic(pos=p, balloon_xy=(c[0] * S, c[1] * S),
                               target_region=tuple(v * S for v in box))
                for p, c, box in self._balloons]
        ballooned = self.tmp / "ballooned.pdf"
        render_ballooned_pdf(src, rows, out_path=ballooned)
        doc = fitz.open(ballooned)
        page = doc[0]
        for op in self._ops:
            kind = op[0]
            if kind == "text":
                _, xy, s, color, size = op
                page.insert_text(xy, s, fontsize=size, color=color)
            elif kind == "line":
                _, a, b, sh, eh, color = op
                an = page.add_line_annot(a, b)
                an.set_line_ends(fitz.PDF_ANNOT_LE_OPEN_ARROW if sh else fitz.PDF_ANNOT_LE_NONE,
                                 fitz.PDF_ANNOT_LE_OPEN_ARROW if eh else fitz.PDF_ANNOT_LE_NONE)
                an.set_colors(stroke=color)
                an.update()
            elif kind == "rect":
                an = page.add_rect_annot(fitz.Rect(op[1]))
                # None = no stroke colour at all ([] clears /C); any other list
                # is written as-is, so 1/3/4-component colours can be tested.
                an.set_colors(stroke=[] if op[2] is None else op[2])
                an.update()
            elif kind == "circle":
                an = page.add_circle_annot(fitz.Rect(op[1]))
                an.set_colors(stroke=RED)
                an.update()
            elif kind == "blue_circle":
                _, c, r, digit = op
                page.draw_circle(c, r, color=(0.0, 0.3, 0.8))
                page.insert_text((c[0] - 3, c[1] + 3), digit, fontsize=9, color=(0.0, 0.3, 0.8))
            elif kind == "ink":
                an = page.add_ink_annot(op[1])
                an.set_colors(stroke=RED)
                an.update()
        doc.save(path)
        doc.close()
        return path

    def build(self):
        """The marked-up page, reopened from disk."""
        path = self.save(self.tmp / "feedback.pdf")
        self._doc = fitz.open(path)
        return self._doc[0]


@pytest.fixture
def page_builder(tmp_path):
    return PageBuilder(tmp_path)


YELLOW = PatternFill(fill_type="solid", fgColor="FFFFFF00")


def make_sheet(path, rows):
    """rows: (pos, char_type, nominal, upper, lower, yellow, remark).
    Same shape as our export: two header rows, data from row 3, G = remark."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inspection"
    ws.append(["Pos.", "Merkmal", "Nennmaß", "O-TOL", "U-TOL"])
    ws.append(["Pos.", "Characteristic", "Nominal value", "Upper-tol", "Lower-tol"])
    for pos, ct, nom, up, lo, yellow, remark in rows:
        ws.append([pos, ct, nom, up, lo, None, remark])
        if yellow:
            for col in range(1, 8):
                ws.cell(row=ws.max_row, column=col).fill = YELLOW
    wb.save(path)
    return path
