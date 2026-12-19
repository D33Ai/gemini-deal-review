"""Exercise the built container on loopback using the CI runner's Chrome."""

import shutil
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

URL = "http://127.0.0.1:8080"


def check(browser, width):
    page = browser.new_page(viewport={"width": width, "height": 980})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL)
    page.locator("#identity").fill("demo-north-full")
    page.click("#sign-in")
    expect(page.locator("#mode")).to_have_text("Offline deterministic baseline")
    expect(page.locator("#status")).to_have_text("Meets minimum")
    expect(page.locator("#source")).to_have_text("AC-03")
    page.select_option("#date", "2026-06-30")
    expect(page.locator("#results")).to_be_hidden()
    page.click("#run")
    expect(page.locator("#status")).to_have_text("Below minimum")
    expect(page.locator("#headroom")).to_have_text("-$60,000")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.screenshot(path=f"previews/alder-{width}.png", full_page=True)
    page.select_option("#deal", "quarry")
    page.select_option("#date", "2026-06-30")
    page.click("#run")
    expect(page.locator("#headroom")).to_have_text("-$1")
    expect(page.locator("#status")).to_have_text("Below minimum")
    expect(page.locator("#reason")).to_contain_text("rounds up")
    page.select_option("#deal", "canopy")
    page.click("#run")
    expect(page.locator("#status")).to_have_text("Review required")
    expect(page.locator("#citation")).to_be_hidden()
    assert not errors, errors
    page.close()
    page = browser.new_page(viewport={"width": width, "height": 980})
    page.goto(URL)
    page.locator("#identity").fill("demo-south-reviewer")
    page.click("#sign-in")
    expect(page.locator("#deal option")).to_have_text(["South Alder", "South Cedar"])
    expect(page.locator("#source")).to_have_text("SA-01")
    page.click("#sign-out")
    expect(page.locator("#identity")).to_be_visible()
    expect(page.locator("#results")).to_be_hidden()
    page.close()
    print(f"Passed analyst and tenant-isolation flows at {width}px")


if __name__ == "__main__":
    Path("previews").mkdir(exist_ok=True)
    with sync_playwright() as p:
        executable = shutil.which("google-chrome") or shutil.which("chromium")
        chrome = p.chromium.launch(executable_path=executable, headless=True)
        for size in (390, 1280):
            check(chrome, size)
        chrome.close()
