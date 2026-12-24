"""A group order with three separate browsers: the host and two friends."""
import re

import httpx
from playwright.sync_api import expect

from test_app import orders, sign_up


def friend(browser, link, name, allergy=None):
    context = browser.new_context(viewport={"width": 390, "height": 844})  # a phone, sharing nothing with the host
    page = context.new_page()
    problems = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(link)
    page.locator("#join-form [name=name]").fill(name)
    if allergy:
        page.locator(f"#join-allergens input[value={allergy}]").check()
    page.get_by_role("button", name="Join").click()
    expect(page.locator("#title")).to_be_visible()
    assert "invite=" not in page.url
    return context, page, problems


def test_three_people_build_and_place_one_order(browser, page, server):
    sign_up(page, server, diet="nonveg", allergens=(), budget="5000")
    page.get_by_role("button", name="Restaurants", exact=True).click()
    page.locator("#results .card").first.get_by_role("button", name="Start group order").click()
    expect(page.locator("#link")).to_have_value(re.compile(r"/group#invite="))
    link = page.locator("#link").input_value()

    asha_context, asha, asha_problems = friend(browser, link, "Meera", "dairy")
    ravi_context, ravi, ravi_problems = friend(browser, link, "Ravi")
    expect(page.locator("#people")).to_contain_text("Meera")  # no reload
    expect(page.locator("#people")).to_contain_text("Ravi")

    asha.locator("#menu button:not([disabled])").first.click()
    expect(asha.locator("#lines")).to_contain_text("Added by Meera")
    ravi.locator("#menu button:not([disabled])").first.click()
    for window in (page, asha, ravi):
        expect(window.locator("#lines")).to_contain_text("Added by Meera")
        expect(window.locator("#lines")).to_contain_text("Added by Ravi")
    expect(ravi.locator("#lines").get_by_role("button", name=re.compile("^Remove"))).to_have_count(1)  # only Ravi's own
    ravi.locator("#lines").get_by_role("button", name=re.compile("^One more")).click()
    expect(page.locator("#lines")).to_contain_text("2 ×")

    for window in (page, asha, ravi):
        expect(window.locator("body")).not_to_contain_text("null")
    page.get_by_role("button", name="Close to changes").click()
    expect(asha.locator("#status")).to_have_text("closed")
    expect(asha.locator("#menu-card")).to_be_hidden()
    expect(asha.locator("#host-actions")).to_be_hidden()
    assert orders(page, server) == []

    page.get_by_role("button", name="Preview order").click()
    expect(page.locator("#preview-box")).to_contain_text("Total ₹")
    page.locator("#preview-box button").click()
    second = page.locator("#preview-box button", has_text="Yes, really")
    expect(page.locator("#order").or_(second)).to_be_visible()
    if second.is_visible():
        second.click()
    expect(page.locator("#order")).to_contain_text("Order ord_")
    for window in (asha, ravi):
        expect(window.locator("#order")).to_contain_text("Order ord_")
    assert len(orders(page, server)) == 1
    assert not asha_problems and not ravi_problems
    asha_context.close()
    ravi_context.close()


def test_a_dead_link_and_a_stranger(browser, page, server):
    page.goto(f"{server}/group#invite=not-a-real-invitation-token")
    page.locator("#join-form [name=name]").fill("Nobody")
    page.get_by_role("button", name="Join").click()
    expect(page.locator("#join-error")).to_contain_text("not valid")
    page.goto(f"{server}/group?id=grp_missing")
    expect(page.locator("#message")).to_contain_text("not signed in")
    assert httpx.get(f"{server}/api/group-orders/grp_missing").status_code == 401
