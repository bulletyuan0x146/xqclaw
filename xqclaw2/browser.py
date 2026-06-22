from __future__ import annotations

from typing import Any

from playwright.async_api import Browser, BrowserContext, Playwright

from xqclaw2.paths import STATE_FILE


async def launch_browser(playwright: Playwright, headless: bool) -> Browser:
    try:
        return await playwright.chromium.launch(channel="chrome", headless=headless)
    except Exception:
        try:
            return await playwright.chromium.launch(headless=headless)
        except Exception as chromium_error:
            raise RuntimeError(
                "Could not launch Chrome or Playwright Chromium. "
                "Install Chrome, or run `uv run playwright install chromium`."
            ) from chromium_error


async def new_context(browser: Browser, *, use_state: bool) -> BrowserContext:
    kwargs: dict[str, Any] = {
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "extra_http_headers": {
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    }
    if use_state and STATE_FILE.exists():
        kwargs["storage_state"] = str(STATE_FILE)
    return await browser.new_context(**kwargs)

