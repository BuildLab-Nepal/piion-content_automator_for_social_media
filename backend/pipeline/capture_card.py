import json
import os
import sys
from contextlib import contextmanager

from playwright.sync_api import sync_playwright


@contextmanager
def isolated_browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel=os.environ.get("SOCIAL_STUDIO_CHROMIUM_CHANNEL") or None,
            chromium_sandbox=True,
            args=["--disable-background-networking"],
            timeout=8000,
        )
        try:
            yield browser
        finally:
            browser.close()


def open_card(browser, width, height):
    context = browser.new_context(
        viewport={"width": width, "height": height}, java_script_enabled=False, offline=True,
        service_workers="block", accept_downloads=False,
    )
    context.route("**/*", lambda route: route.abort())
    return context


# Resolves once web fonts are ready and every image has decoded, or after a bounded wait.
WAIT_FOR_ASSETS = """
async (limit) => {
  const images = Array.from(document.images, (image) =>
    image.complete && image.naturalWidth ? null : image.decode().catch(() => null));
  const settled = Promise.all([document.fonts ? document.fonts.ready : null, ...images]);
  const timeout = new Promise((resolve) => setTimeout(resolve, limit));
  await Promise.race([settled, timeout]);
  return Array.from(document.images).every((image) => image.complete);
}
"""


def wait_for_assets(page, limit_ms=2000):
    try:
        return page.evaluate(WAIT_FOR_ASSETS, limit_ms)
    except Exception:  # noqa: BLE001 - a missing font or image must not block an otherwise valid capture.
        return False


def load_card(page, html):
    page.set_content(html, wait_until="load", timeout=2500)
    wait_for_assets(page)
    if page.evaluate("document.documentElement.scrollHeight") > page.viewport_size["height"]:
        raise ValueError("Card overflows the viewport")


def snapshot(page):
    return page.screenshot(type="png", timeout=3500, animations="disabled")


def main():
    # Stdin is a single request from the parent renderer, which closes the pipe after writing it.
    request = json.load(sys.stdin.buffer)
    with isolated_browser() as browser:
        with open_card(browser, request["width"], request["height"]) as context:
            page = context.new_page()
            load_card(page, request["html"])
            sys.stdout.buffer.write(snapshot(page))


if __name__ == "__main__":
    main()
