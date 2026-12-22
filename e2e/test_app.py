"""What a user does in the web page, start to finish."""
import re
import uuid

import httpx
from playwright.sync_api import expect

PASSWORD = "e2e-test-password"  # a throwaway account on a throwaway database


def sign_up(page, base, *, diet="veg", allergens=("peanut",), budget="500") -> str:
    email = f"e2e-{uuid.uuid4().hex[:10]}@example.com"
    page.goto(base)
    page.get_by_role("button", name="New here? Create an account").click()
    form = page.locator("#auth-form")
    form.locator("[name=email]").fill(email)
    form.locator("[name=password]").fill(PASSWORD)
    form.locator("[name=name]").fill("Asha")
    form.locator("[name=city]").select_option("Bengaluru")
    form.locator("[name=diet]").select_option(diet)
    for allergen in allergens:
        form.locator(f"input[value={allergen}]").check()
    form.locator("[name=budget]").fill(budget)
    page.locator("#auth-submit").click()
    expect(page.locator("#messages")).to_contain_text("Hi Asha!")
    return email


def say(page, text):
    page.locator("#input").fill(text)
    page.locator("#send").click()
    expect(page.locator("#send")).to_be_enabled()


def orders(page, base):
    token = page.evaluate("sessionStorage.getItem('token')")
    return httpx.get(f"{base}/api/orders", headers={"Authorization": f"Bearer {token}"}).json()["orders"]


def test_register_sign_out_and_log_in(page, server):
    email = sign_up(page, server)
    page.get_by_role("button", name="Sign out").click()
    expect(page.locator("#auth-title")).to_have_text("Sign in")
    page.locator("#auth-form [name=email]").fill(email)
    page.locator("#auth-form [name=password]").fill("not-the-password")
    page.locator("#auth-submit").click()
    expect(page.locator("#auth-error")).to_contain_text("incorrect")
    page.locator("#auth-form [name=password]").fill(PASSWORD)
    page.locator("#auth-submit").click()
    expect(page.locator("#messages")).to_contain_text("Hi Asha!")
    expect(page.locator("#planner")).to_have_text("Offline rule planner (not AI)")


def test_browse_and_change_the_cart(page, server):
    sign_up(page, server, budget="2000")
    page.get_by_role("button", name="Restaurants", exact=True).click()
    card = page.locator("#results .card").first
    expect(card).to_be_visible()
    name = card.locator("h3").inner_text()
    card.get_by_role("button", name="Add").first.click()
    cart = page.locator("#cart")
    expect(cart.locator("h3")).to_have_text(name)
    cart.get_by_role("button", name=re.compile("^One more")).click()
    expect(cart.locator(".qty span")).to_have_text("2")
    cart.get_by_role("button", name=re.compile("^One less")).click()
    expect(cart.locator(".qty span")).to_have_text("1")
    cart.get_by_role("button", name="Clear").click()
    expect(cart).to_contain_text("Empty")


def test_chat_preview_confirm_track_and_cancel(page, server):
    sign_up(page, server)
    say(page, "Something spicy under ₹300, I'm vegetarian")
    expect(page.locator(".trace code").first).to_contain_text("search_restaurants")
    expect(page.locator(".trace")).to_contain_text("preview_order")
    expect(page.locator("#messages")).to_contain_text('Say "yes" to place this order.')
    expect(page.locator("#cart")).to_contain_text("Total")
    assert orders(page, server) == []  # nothing is ordered before the user agrees

    page.get_by_role("button", name="Yes, place it").click()
    expect(page.locator("#messages")).to_contain_text("Order placed!")
    expect(page.locator("#cart")).to_contain_text("Empty")
    tracking = page.locator("#tracking")
    expect(tracking).to_contain_text("placed")
    expect(tracking).to_contain_text("accepted")  # pushed by the server, no reload
    expect(page.locator("#messages")).to_contain_text("Order update:")

    tracking.get_by_role("button", name="Cancel order").click()
    expect(tracking).to_contain_text("cancelled")
    assert orders(page, server)[0]["status"] == "CANCELLED"
    say(page, "track my order")
    expect(page.locator("#messages")).to_contain_text(re.compile("cancelled", re.I))


def test_saying_no_places_nothing(page, server):
    sign_up(page, server)
    say(page, "masala dosa")
    page.get_by_role("button", name="No", exact=True).click()
    expect(page.locator("#messages")).to_contain_text("will not place it")
    assert orders(page, server) == []


def test_reply_streams_with_a_tool_trace(page, model_server):
    sign_up(page, model_server)
    expect(page.locator("#planner")).to_have_text("AI: scripted/test-double")
    page.locator("#input").fill("what is in my cart")
    page.locator("#send").click()
    expect(page.locator(".trace")).to_contain_text("view_cart")
    reply = page.locator(".msg.bot").last
    expect(reply).to_contain_text("First half of the reply.")
    expect(reply).not_to_contain_text("Second half")  # shown before the model has finished
    expect(reply).to_contain_text("Second half of the reply.")
