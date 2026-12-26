from playwright.sync_api import expect

from test_app import orders, sign_up


def test_suggestions_show_and_add_only_on_request(page, server):
    sign_up(page, server, budget="600")
    panel = page.locator("#suggestions")
    expect(panel).to_be_visible()
    expect(panel.locator("summary")).to_contain_text("Suggested for lunch")
    panel.locator("summary").click()
    expect(page.locator("#suggestions-context")).to_contain_text("weather is unavailable")  # weather is off in CI
    expect(page.locator("#cart")).to_contain_text("Empty")
    button = panel.locator("#suggestion-list .row button").first
    name = button.get_attribute("aria-label").removeprefix("Add ").removesuffix(" to cart")
    button.click()
    expect(page.locator("#cart")).to_contain_text(name)
    assert orders(page, server) == []
