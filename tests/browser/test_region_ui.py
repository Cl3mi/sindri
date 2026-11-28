"""The remove-region tool in a real browser (B2 design §4): draw, preview,
pick, and one undo restores. Skips without Playwright or a Chromium build,
like test_review_ui.py, whose server and page fixtures it reuses."""
import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from tests.browser.test_review_ui import page, server  # noqa: E402,F401  (fixtures)


def _markers(pg):
    return pg.locator("#marker-layer .marker").count()


def _drag(pg, x0, y0, x1, y1):
    """Drag a region given in PLAN px. Membership is decided by the ANCHOR
    centre, which the campaign builder leaves where the fixture put it
    (r1..r4 at x 390/610/830/1050, y 1530), whereas it re-places every bubble,
    so bubble positions say nothing about what a box catches."""
    img = pg.locator("#plan-stage img")
    bb = img.bounding_box()
    s = bb["width"] / img.evaluate("el => el.naturalWidth")
    pt = lambda x, y: (bb["x"] + x * s, bb["y"] + y * s)
    pg.keyboard.press("x")
    pg.mouse.move(*pt(x0, y0))
    pg.mouse.down()
    pg.mouse.move(*pt(x1, y1), steps=8)
    pg.mouse.up()


def test_a_region_preview_commits_on_a_reason_and_one_undo_restores(page):
    before = _markers(page)
    _drag(page, 250, 1470, 720, 1600)      # catches r1 and r2, not r3
    card = page.locator(".region-card")
    card.wait_for(timeout=5000)
    assert card.locator(".reason-title").inner_text().startswith("Remove 2 balloons")
    assert page.locator(".marker.region-doomed").count() == 2
    page.keyboard.press("2")
    page.wait_for_timeout(300)
    assert _markers(page) == before - 2
    assert page.locator(".region-card").count() == 0
    page.keyboard.press("Control+z")
    page.wait_for_timeout(300)
    assert _markers(page) == before


def test_escape_cancels_a_region_preview_without_a_trace(page):
    before = _markers(page)
    # r3 and r4: disjoint from the first test, so each stands alone if the
    # other fails midway.
    _drag(page, 690, 1470, 1140, 1600)
    page.locator(".region-card").wait_for(timeout=5000)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert page.locator(".region-card").count() == 0
    assert page.locator(".marker.region-doomed").count() == 0
    assert _markers(page) == before
