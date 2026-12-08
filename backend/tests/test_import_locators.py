"""An imported locator must resolve the same elements Playwright's own would.

The importer rewrites ``page.getByRole(...)`` and friends into selector strings
the recorder replays. Both go through the same browser, but not the same engine,
and they disagree more often than they look: ``getByRole`` matches the
accessible name as a *substring* while ``role=...[name=]`` matches it exactly,
``getByLabel`` also reads ``<label for>``, and ``getByPlaceholder`` is
case-insensitive and substring. These cases pin the mapping to the behaviour
measured here, so a Playwright upgrade that changes it fails in CI instead of
failing a customer's recording.

The browser is skipped when Chromium cannot start (no system libraries in CI).
Set ``PLAYWRIGHT_CDP_URL`` to reuse a browser already listening on a CDP port,
which is how this runs in sandboxes where Playwright's pipe launch is blocked.
"""
import os

import pytest

from product import parse_playwright

HTML = """
<button data-k="b1">Save</button>
<button data-k="b2">Save changes</button>
<button data-k="b3" aria-labelledby="lbl"><span id="lbl">Publish</span></button>
<label for="e2">Email address</label><input id="e2" data-k="i2">
<input data-k="i1" aria-label="Email address">
<label>Password <input data-k="i3"></label>
<input data-k="p1" placeholder="Password">
<input data-k="p2" placeholder="password">
<input data-k="p3" placeholder="Your password here">
<button data-k="t1" data-testid="save-btn">Save plan</button>
<a data-k="a1" href="/pricing">Pricing</a>
"""

CASES = [
    ("partial accessible name",
     'await page.getByRole("button", { name: "Save" }).click();',
     lambda page: page.get_by_role("button", name="Save")),
    ("name from aria-labelledby",
     'await page.getByRole("button", { name: "Publish" }).click();',
     lambda page: page.get_by_role("button", name="Publish")),
    ("label element",
     'await page.getByLabel("Email address").fill("ada@example.com");',
     lambda page: page.get_by_label("Email address")),
    ("placeholder",
     'await page.getByPlaceholder("Password").fill("hunter2");',
     lambda page: page.get_by_placeholder("Password")),
    ("test id",
     'await page.getByTestId("save-btn").click();',
     lambda page: page.get_by_test_id("save-btn")),
    ("text",
     'await page.getByText("Pricing").click();',
     lambda page: page.get_by_text("Pricing")),
]
IDS = [case[0] for case in CASES]


def _keys(locator):
    return sorted(locator.nth(i).get_attribute("data-k") for i in range(locator.count()))


def _owners(locator):
    """The fixture control each match belongs to (a text fallback may hit its child)."""
    return sorted(locator.nth(i).evaluate("el => (el.closest('[data-k]') || el).getAttribute('data-k')")
                  for i in range(locator.count()))


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright

    cdp = os.environ.get("PLAYWRIGHT_CDP_URL")
    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(cdp) if cdp else p.chromium.launch()
            tab = browser.contexts[0].pages[0] if cdp else browser.new_page()
            tab.set_content(HTML)
            yield tab
            browser.close()
    except Exception as exc:  # no driver, no browser, or no shared libraries
        pytest.skip(f"no working Chromium: {exc}")


@pytest.mark.parametrize("label,source,playwright_locator", CASES, ids=IDS)
def test_imported_selector_resolves_what_playwright_resolves(page, label, source, playwright_locator):
    step = parse_playwright(source)[0]
    wanted = _keys(playwright_locator(page))
    got = _keys(page.locator(step["selector"]))
    assert wanted, f"{label}: the fixture no longer exercises Playwright's locator"
    assert got == wanted, f"{label}: {step['selector']!r} resolved {got}, Playwright resolved {wanted}"


@pytest.mark.parametrize("label,source,playwright_locator", CASES, ids=IDS)
def test_fallbacks_only_widen_toward_the_same_controls(page, label, source, playwright_locator):
    step = parse_playwright(source)[0]
    wanted = set(_keys(playwright_locator(page)))
    for selector in step.get("fallback_selectors") or []:
        # A fallback may land on a child of the control (text= finds the span a
        # button's name comes from, and clicking it still activates the button),
        # but never on a different control.
        resolved = set(_owners(page.locator(selector)))
        assert resolved, f"{label}: fallback {selector!r} resolved nothing"
        assert resolved <= wanted, f"{label}: fallback {selector!r} resolved {sorted(resolved)} outside {sorted(wanted)}"
