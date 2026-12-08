"""Import coverage for pasted Playwright tests (``product.parse_playwright``).

The importer is what a user meets when they paste a real test from their own
repo, so these cases pin the constructs that used to be dropped silently:
``locator()``, the ``getBy*`` family, chained calls split across lines, Python's
``get_by_role``/two-argument spelling, scrolls and assertions.
"""
from product import parse_playwright

MODERN_TEST = """
import { test, expect } from '@playwright/test';

test('signup', async ({ page }) => {
  await page.goto('https://example.com/signup');
  await page
    .getByRole('button', { name: 'Create account' })
    .click();
  await page.getByLabel('Email').fill('ada@example.com');
  await page.getByPlaceholder('Password').fill('hunter2hunter2');
  await page.getByTestId('plan-pro').hover();
  await page.mouse.wheel(0, 640);
  await page.waitForTimeout(1500);
  expect(page.getByText('Welcome')).toContainText('Welcome');
});
"""


def test_modern_chain_covers_every_action():
    steps = parse_playwright(MODERN_TEST)
    assert [s["action"] for s in steps] == ["goto", "click", "type", "type", "hover", "scroll", "wait", "assert"]


def test_role_and_name_become_a_role_selector():
    click = parse_playwright(MODERN_TEST)[1]
    assert click["selector"] == 'role=button[name*="Create account"i]'
    assert click["fallback_selectors"] == ['role=button[name="Create account"i]', "text=Create account"]


def test_locator_families_map_to_recordable_selectors():
    steps = parse_playwright(MODERN_TEST)
    assert steps[2]["selector"] == 'internal:label="Email"'
    assert steps[2]["fallback_selectors"] == ['[aria-label="Email"]', 'label:text-is("Email") + input']
    assert steps[2]["text"] == "ada@example.com"
    assert steps[3]["selector"] == '[placeholder*="Password" i]'
    assert steps[3]["fallback_selectors"] == ['[placeholder="Password" i]']
    assert steps[4]["selector"] == '[data-testid="plan-pro"]'


def test_scroll_wait_and_assert_values():
    steps = parse_playwright(MODERN_TEST)
    assert steps[5]["amount"] == 640
    assert steps[6]["wait_ms"] == 1500
    assert steps[7]["text"] == "Welcome"


def test_locator_chain_in_any_order():
    steps = parse_playwright(
        "await page.locator('#save').click();\n"
        "await page.locator('.menu').first().hover();\n"
    )
    assert steps[0] == {"action": "click", "selector": "#save", "caption": "Click #save", "voiceover": ""}
    assert steps[1]["action"] == "hover"
    assert steps[1]["selector"] == ".menu"


def test_python_spellings_and_two_argument_calls():
    source = (
        "page.goto('https://example.com')\n"
        "page.get_by_role('button', name='Save').click()\n"
        "page.fill('#email', 'ada@example.com')\n"
        "page.click('#go')\n"
        "page.keyboard.press('Enter')\n"
    )
    steps = parse_playwright(source)
    assert [s["action"] for s in steps] == ["goto", "click", "type", "click", "press"]
    assert steps[1]["selector"] == 'role=button[name*="Save"i]'
    assert steps[2]["selector"] == "#email" and steps[2]["text"] == "ada@example.com"
    assert steps[3]["selector"] == "#go"
    assert steps[4]["text"] == "Enter"


def test_double_slash_inside_a_url_is_not_a_comment():
    steps = parse_playwright("await page.goto('https://demo.playwright.dev/todomvc');")
    assert steps == [{"action": "goto", "url": "https://demo.playwright.dev/todomvc",
                      "caption": "Open https://demo.playwright.dev/todomvc", "voiceover": ""}]


def test_comments_are_ignored():
    steps = parse_playwright(
        "// page.goto('https://ignored.example');\n"
        "/* page.click('#also-ignored') */\n"
        "page.goto('https://kept.example')\n"
    )
    assert [s.get("url") for s in steps] == ["https://kept.example"]


def test_scroll_inside_evaluate():
    steps = parse_playwright("await page.evaluate('window.scrollBy(0, 320)');")
    assert steps[0]["action"] == "scroll" and steps[0]["amount"] == 320


def test_wait_is_clamped_to_the_step_limit():
    assert parse_playwright("await page.waitForTimeout(90000);")[0]["wait_ms"] == 30000


def test_unsupported_statements_are_skipped_not_guessed():
    source = (
        "await page.setViewportSize({ width: 390, height: 844 });\n"
        "expect(page).toHaveURL(/dashboard/);\n"
        "expect(page.getByText('Hi')).toBeVisible();\n"
        "await page.screenshot({ path: 'x.png' });\n"
    )
    assert parse_playwright(source) == []


def test_quotes_and_line_continuations():
    source = 'await page\n  .getByRole("link", { name: "Pricing" })\n  .click();\n'
    steps = parse_playwright(source)
    assert steps[0]["selector"] == 'role=link[name*="Pricing"i]'
