"""B3b (docs/plans/2026-12-07-b3b-table-drop-registration.md): ruled tables on
a drawing are read as callouts, and the client crossed them out. A table is a
connected grid of edge-sharing cells with >= 6 cells in >= 3 rows and >= 2
columns, so a GD&T frame (one row of cells) never qualifies. Synthetic
drawings only."""
from PIL import Image, ImageDraw

from app.pipeline.tables import in_table, table_regions


def _page():
    return Image.new("RGB", (2000, 1400), "white")


def _grid(draw, x0, y0, cols, rows, cw=120, ch=40):
    for r in range(rows):
        for c in range(cols):
            x, y = x0 + c * cw, y0 + r * ch
            draw.rectangle((x, y, x + cw, y + ch), outline="black", width=2)
    return (x0, y0, x0 + cols * cw, y0 + rows * ch)


def _close(a, b, tol=6):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


def test_a_ruled_table_is_one_region():
    im = _page()
    want = _grid(ImageDraw.Draw(im), 200, 200, cols=3, rows=4)
    regions = table_regions(im)
    assert len(regions) == 1 and _close(regions[0], want)


def test_a_gdt_frame_is_not_a_table():
    im = _page()
    _grid(ImageDraw.Draw(im), 200, 200, cols=4, rows=1, cw=50)
    assert table_regions(im) == []


def test_two_stacked_frames_are_not_a_table():
    im = _page()
    _grid(ImageDraw.Draw(im), 200, 200, cols=3, rows=2, cw=50)
    assert table_regions(im) == []


def test_lone_boxed_callouts_are_not_a_table():
    im = _page()
    d = ImageDraw.Draw(im)
    for k in range(8):                   # boxed basic dimensions, far apart
        d.rectangle((100 + 200 * k, 600, 180 + 200 * k, 640), outline="black", width=2)
    assert table_regions(im) == []


def test_two_tables_are_two_regions():
    im = _page()
    d = ImageDraw.Draw(im)
    _grid(d, 100, 100, cols=2, rows=3)
    _grid(d, 1200, 900, cols=4, rows=5)
    assert len(table_regions(im)) == 2


def test_a_blank_page_has_no_tables():
    assert table_regions(_page()) == []


def test_in_table_reads_the_box_centre():
    region = [(200, 200, 560, 360)]
    assert in_table((300, 250, 340, 270), region)
    # A box overlapping the table's edge counts by its centre: (205, 260) is in.
    assert in_table((150, 250, 260, 270), region)
    assert not in_table((100, 250, 180, 270), region)
    assert not in_table((600, 250, 640, 270), region)


def test_table_drop_spares_material_core_and_gdt_rows():
    """The client wants material, coating and weight "99% of the time", from
    the table or anywhere; and a GD&T row is never a table cell's text."""
    from app.models import Characteristic
    from app.pipeline.tables import table_drop
    region = [(200, 200, 560, 360)]
    box = (300, 250, 340, 270)

    def row(**kw):
        return Characteristic(pos=1, target_region=box, **kw)
    assert table_drop(row(kind="dimension", raw_text="12"), region)
    assert not table_drop(row(kind="material", raw_text="S235JR"), region)
    assert not table_drop(row(kind="gdt", raw_text="0.1"), region)
    assert not table_drop(row(kind="dimension", raw_text="12"), [])
    assert not table_drop(Characteristic(pos=1, kind="dimension"), region)
