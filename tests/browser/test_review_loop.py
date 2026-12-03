"""Real-browser checks for the review loop (docs/plans/2026-12-03-review-loop-design.md).

Reuses test_review_ui.py's live campaign-only server over the synthetic bundle
(8 flagged rows r1..r8, never client data). This module gets its own server, so
its rows start fresh; each test still uses its own rows, because every action is
journaled and survives into the next test. SKIPS without Chromium.
"""
from tests.browser.test_review_ui import _center, page, server  # noqa: F401  (fixtures)


def _selected(page):
    return page.evaluate("() => document.querySelector('tr.selected[data-id]')?.dataset.id ?? null")


def _select(page, row):
    page.locator(f'.marker[data-id="{row}"]').click()
    page.wait_for_timeout(200)
    assert _selected(page) == row


def test_arrows_and_jk_step_through_the_table(page):
    url = page.url
    _select(page, "r3")
    page.keyboard.press("ArrowDown")
    assert _selected(page) == "r4"
    page.keyboard.press("k")
    assert _selected(page) == "r3"
    page.keyboard.press("j")
    assert _selected(page) == "r4"
    assert page.url == url


def test_enter_accepts_and_moves_to_the_next(page):
    _select(page, "r5")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    assert _selected(page) == "r6"
    assert "reviewed" in page.locator('tr[data-id="r5"]').get_attribute("class")


def test_under_review_filter_enter_lands_on_the_row_below(page):
    cls = page.locator('tr[data-id="r7"]').get_attribute("class")
    assert "review" in (cls or "").split()        # "review", not "reviewed"
    page.keyboard.press("2")                      # Review filter
    _select(page, "r7")
    page.keyboard.press("Enter")
    page.wait_for_timeout(200)
    assert _selected(page) == "r8"
    assert "hidden" in page.locator('tr[data-id="r7"]').get_attribute("class")
    page.keyboard.press("1")                      # back to All for later tests


def test_delete_then_digit_deletes_and_advances(page):
    _select(page, "r2")
    page.keyboard.press("Delete")
    page.wait_for_function("() => !document.querySelector('.marker[data-id=\"r2\"]')")
    assert page.locator('.marker[data-id="r2"]').count() == 0
    assert _selected(page) == "r3"
    page.keyboard.press("1")                      # reason for the delete
    page.wait_for_function("() => !document.querySelector('.reason-popover')")
    assert page.locator(".reason-popover").count() == 0
    assert _selected(page) == "r3"


def test_e_edits_the_nominal_and_stays(page):
    _select(page, "r1")
    page.keyboard.press("e")
    focused = page.evaluate("() => [document.activeElement.dataset.id,"
                            " document.activeElement.dataset.field]")
    assert focused == ["r1", "nominal"]
    page.keyboard.type("42")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    page.keyboard.press("2")                      # reason for the edit
    page.wait_for_timeout(200)
    assert page.locator('td[data-id="r1"][data-field="nominal"]').inner_text() == "42"
    assert _selected(page) == "r1"


def test_alt_arrow_nudges_and_plain_arrow_does_not(page):
    url = page.url
    _select(page, "r8")
    x0, _ = _center(page, "r8")
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(150)
    assert abs(_center(page, "r8")[0] - x0) < 0.5
    page.keyboard.press("Alt+ArrowRight")
    page.wait_for_timeout(150)
    assert _center(page, "r8")[0] > x0 + 0.5
    assert page.url == url                        # Alt+→ is not browser "forward"


def test_loop_keys_do_nothing_on_the_work_list(page):
    """Leaving a drawing does not clear its rows from memory, so before the
    review-screen guard Enter on the work list journaled an accept on the
    hidden drawing (and j / Delete stepped or deleted there too). The loop
    keys must act only while a drawing is open for review."""
    doc_url = page.url
    _select(page, "r4")
    page.evaluate("() => { location.hash = '#/'; }")
    page.wait_for_function(
        "() => document.getElementById('review-bar-nav').hidden"
        " || getComputedStyle(document.getElementById('review-bar-nav')).display === 'none'")
    page.keyboard.press("Enter")
    page.keyboard.press("j")
    page.keyboard.press("Delete")
    page.wait_for_timeout(300)
    page.goto(doc_url)
    page.wait_for_selector('.marker[data-id="r4"]')
    assert page.locator('.marker[data-id="r4"]').count() == 1
    assert "reviewed" not in page.locator('tr[data-id="r4"]').get_attribute("class")
    # Returning via the hash keeps the in-memory session, so the checks above
    # never touch the SERVER journal. Wait past the journal's 500 ms flush
    # backoff so any pending event has been sent, then reload from the server.
    page.wait_for_timeout(1000)
    page.reload()
    page.wait_for_selector('.marker[data-id="r4"]', timeout=30000)
    assert page.locator('.marker[data-id="r4"]').count() == 1
    assert "reviewed" not in page.locator('tr[data-id="r4"]').get_attribute("class")


def test_undo_does_nothing_on_the_work_list(page):
    """The undo stack survives leaving a drawing, so Ctrl+Z on the work list
    used to retract the last op on a drawing nobody could see. r6 is accepted
    here and by no other test (r4 / r3 are used by the neighbours, which never
    change them), so the test does not depend on order."""
    doc_url = page.url
    _select(page, "r6")
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.querySelector('tr[data-id=\"r6\"]').classList.contains('reviewed')")
    page.evaluate("() => { location.hash = '#/'; }")
    page.wait_for_function(
        "() => document.getElementById('review-bar-nav').hidden"
        " || getComputedStyle(document.getElementById('review-bar-nav')).display === 'none'")
    page.keyboard.press("Control+z")
    page.wait_for_timeout(1000)               # past the journal's flush backoff
    page.goto(doc_url)
    page.reload()
    page.wait_for_selector('.marker[data-id="r6"]', timeout=30000)
    assert "reviewed" in page.locator('tr[data-id="r6"]').get_attribute("class")


def test_delete_does_nothing_behind_the_help_modal(page):
    """The help modal owns the keyboard: Delete behind it used to remove the
    selected balloon unseen. r3 is only ever selected by the other tests."""
    _select(page, "r3")
    page.keyboard.press("?")
    page.wait_for_function(
        "() => document.getElementById('modal-backdrop').dataset.open === 'true'")
    page.keyboard.press("Delete")
    page.wait_for_timeout(300)
    page.keyboard.press("Escape")             # the modal closes itself
    page.wait_for_function(
        "() => document.getElementById('modal-backdrop').dataset.open !== 'true'")
    assert page.locator('.marker[data-id="r3"]').count() == 1
    assert _selected(page) == "r3"
