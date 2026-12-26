"""CI smoke test of the public demo. Each viewport starts in a fresh incognito context."""

import os

from playwright.sync_api import expect, sync_playwright

SITE = os.getenv("TWIGGY_SITE", "https://twiggy-genie-43z.pages.dev/")


def check(browser, width, height):
    context = browser.new_context(viewport={"width": width, "height": height})
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    response = page.goto(SITE, wait_until="domcontentloaded", timeout=120000)
    assert response and response.ok
    expect(page.get_by_text("GENIE IS READY", exact=True)).to_be_visible(timeout=120000)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.get_by_role("button", name="Orders", exact=True).click()
    expect(page.get_by_text("Your first order will appear here.")).to_be_visible()
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_text("🌶️ Spicy under ₹300", exact=True).click()
    send = page.get_by_role("button", name="Send", exact=True)
    activity = page.get_by_text("Genie activity · 4 steps")
    expect(activity).to_be_visible(timeout=20000)
    activity.click()
    expect(page.get_by_text("✓ Search nearby restaurants")).to_be_visible()
    activity.click()
    expect(page.get_by_text("1 × Mysore Masala Dosa", exact=False)).to_contain_text("₹272")
    expect(page.get_by_text("1 × Mysore Masala Dosa", exact=False)).to_contain_text("18 min")
    expect(send).to_be_enabled(timeout=15000)
    page.get_by_role("button", name="No, keep cart").click()
    expect(page.get_by_text("Checkout stopped.", exact=False)).to_be_visible(timeout=15000)
    expect(send).to_be_enabled(timeout=15000)
    if width < 800:
        page.get_by_role("button", name="Cart", exact=True).click()
    page.get_by_role("button", name="Review order", exact=False).click()
    expect(send).to_be_enabled(timeout=15000)
    page.get_by_role("button", name="Yes, place order").click(timeout=15000)
    expect(page.locator("#trip .delivery.celebrate")).to_be_visible(timeout=15000)
    expect(page.locator("#composer")).to_be_in_viewport()
    expect(send).to_be_enabled(timeout=15000)
    tracker = page.get_by_role("article", name="Delivery tracker", exact=False)
    expect(tracker).to_be_visible()
    expect(tracker.get_by_text("Simulated route")).to_be_visible()
    expect(tracker.locator("li[aria-current=step]")).to_have_count(1)
    expect(tracker.locator("svg .journey")).to_be_visible()
    expect(tracker.locator(".rider").first).to_have_attribute("visibility", "visible")
    expect(tracker.get_by_role("button", name="Follow rider")).to_be_visible()
    tracker.get_by_role("button", name="Follow rider").click()
    tracker.get_by_role("button", name="Full route").click()
    tracker.get_by_role("button", name="← Genie chat").click()
    expect(page.locator("#messages .delivery")).to_be_in_viewport()
    expect(page.locator("#messages")).not_to_contain_text("confirm_high_value")
    expect(page.locator("#messages")).not_to_contain_text("place_order")
    page.locator("#tripLink").click()
    expect(page.locator("#trip .delivery")).to_be_in_viewport()
    page.reload(wait_until="domcontentloaded")
    expect(tracker).to_be_visible(timeout=20000)
    page.get_by_role("button", name="Orders", exact=True).click()
    page.get_by_role("button", name="View delivery").click()
    expect(tracker).to_have_count(1)
    expect(tracker).to_be_in_viewport()
    if width < 800:
        page.get_by_role("button", name="Cart", exact=True).click()
    page.get_by_role("button", name="Cancel order", exact=True).click(timeout=15000)
    expect(page.get_by_text("· Cancelled", exact=False).first).to_be_visible(timeout=20000)
    expect(tracker.get_by_text("Order cancelled")).to_be_visible()
    expect(tracker.locator(".route-map")).to_be_hidden()
    assert not errors, errors
    context.close()
    print(
        f"Fresh Chromium {width}x{height}: guest, preview, decline, checkout, cancellation passed"
    )


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for size in [(1280, 720), (390, 844)]:
            check(browser, *size)
        browser.close()
