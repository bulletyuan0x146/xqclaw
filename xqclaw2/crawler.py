from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Response, async_playwright

from xqclaw2.browser import launch_browser, new_context
from xqclaw2.paths import STATE_FILE, XUEQIU_HOME


HOME_TIMELINE_PATH = "/v4/statuses/home_timeline.json"


@dataclass(frozen=True)
class CrawlResult:
    bodies: list[dict[str, Any]]
    pages_fetched: int
    stop_reason: str


def page_signature(body: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    items = body.get("home_timeline")
    first_id = None
    last_id = None
    if isinstance(items, list) and items:
        first = items[0]
        last = items[-1]
        if isinstance(first, dict) and isinstance(first.get("id"), int):
            first_id = first["id"]
        if isinstance(last, dict) and isinstance(last.get("id"), int):
            last_id = last["id"]
    next_max_id = body.get("next_max_id") if isinstance(body.get("next_max_id"), int) else None
    return first_id, last_id, next_max_id


async def fetch_home_timeline_pages(
    *,
    headless: bool = True,
    wait_ms: int = 12000,
    max_pages: int = 3,
    scroll_pause_ms: int = 2500,
) -> CrawlResult:
    if not STATE_FILE.exists():
        raise RuntimeError(
            f"Missing {STATE_FILE}. Run `uv run python tools/xueqiu_probe.py login` first."
        )

    async with async_playwright() as playwright:
        browser = await launch_browser(playwright, headless=headless)
        try:
            context = await new_context(browser, use_state=True)
            page = await context.new_page()
            captured: list[dict[str, Any]] = []
            seen_signatures: set[tuple[int | None, int | None, int | None]] = set()

            async def handle_response(response: Response) -> None:
                if HOME_TIMELINE_PATH not in response.url:
                    return
                content_type = response.headers.get("content-type", "")
                if "json" not in content_type:
                    return
                try:
                    text = await response.text()
                    body = json.loads(text)
                except Exception:
                    return
                if isinstance(body, dict) and isinstance(body.get("home_timeline"), list):
                    signature = page_signature(body)
                    if signature in seen_signatures:
                        return
                    seen_signatures.add(signature)
                    captured.append(body)

            page.on("response", handle_response)
            await page.goto(XUEQIU_HOME, wait_until="domcontentloaded")
            await page.wait_for_timeout(wait_ms)

            if not captured:
                raise RuntimeError(
                    "Did not capture /v4/statuses/home_timeline.json. "
                    "Try rerunning login, increasing --wait-ms, or running without --headless."
                )

            previous_count = len(captured)
            stagnant_scrolls = 0
            while len(captured) < max_pages and stagnant_scrolls < 2:
                await page.mouse.wheel(0, 5000)
                await page.wait_for_timeout(scroll_pause_ms)
                if len(captured) == previous_count:
                    stagnant_scrolls += 1
                else:
                    previous_count = len(captured)
                    stagnant_scrolls = 0

            stop_reason = "max_pages" if len(captured) >= max_pages else "no_more_pages"
            return CrawlResult(
                bodies=captured[:max_pages],
                pages_fetched=min(len(captured), max_pages),
                stop_reason=stop_reason,
            )
        finally:
            await browser.close()


async def fetch_home_timeline_once(*, headless: bool = True, wait_ms: int = 12000) -> dict[str, Any]:
    result = await fetch_home_timeline_pages(headless=headless, wait_ms=wait_ms, max_pages=1)
    return result.bodies[-1]
