#!/usr/bin/env python3
"""Probe Xueqiu timeline endpoints with a browser-backed login state.

This script intentionally does not bypass captchas or WAF checks. It opens a
real browser for manual login, saves Playwright's storage state, then reuses
that state to request candidate JSON endpoints and print their response shape.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from playwright.async_api import Page, async_playwright
except ModuleNotFoundError as error:
    raise SystemExit(
        "Missing dependency: playwright.\n"
        "Run:\n"
        "  python3 -m venv .venv\n"
        "  . .venv/bin/activate\n"
        "  python -m pip install -e ."
    ) from error

from xqclaw2.browser import launch_browser, new_context
from xqclaw2.paths import STATE_DIR, STATE_FILE, XUEQIU_HOME


OUTPUT_DIR = STATE_DIR / "probe_outputs"

ENDPOINTS = {
    "home_timeline": (
        "https://xueqiu.com/statuses/home_timeline.json"
        "?since_id=-1&max_id=-1&count={count}"
    ),
    "v4_home_timeline": (
        "https://xueqiu.com/v4/statuses/home_timeline.json"
        "?source=user&count={count}"
    ),
    "friends_timeline": (
        "https://xueqiu.com/statuses/friends/timeline.json"
        "?count={count}&page=1"
    ),
    "public_timeline": (
        "https://xueqiu.com/v4/statuses/public_timeline_by_category.json"
        "?since_id=-1&max_id=-1&count={count}&category=-1"
    ),
}


def now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


async def save_login_state(headless: bool) -> None:
    async with async_playwright() as playwright:
        browser = await launch_browser(playwright, headless=headless)
        try:
            context = await new_context(browser, use_state=False)
            page = await context.new_page()
            await page.goto(XUEQIU_HOME, wait_until="domcontentloaded")
            print("\nOpened Xueqiu in Chrome.")
            print("Please log in manually in the browser window.")
            print("After the page shows your logged-in account, return here and press Enter.")
            input()
            STATE_DIR.mkdir(parents=True, exist_ok=True)
            await context.storage_state(path=str(STATE_FILE))
            print(f"Saved login state to {STATE_FILE}")
        finally:
            await browser.close()


async def probe_endpoint(page: Page, name: str, url: str) -> dict[str, Any]:
    response = await page.request.get(
        url,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Referer": XUEQIU_HOME,
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    text = await response.text()
    content_type = response.headers.get("content-type", "")
    parsed: Any
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = {"_non_json_preview": text[:1000]}

    result = {
        "name": name,
        "url": url,
        "status": response.status,
        "ok": response.ok,
        "content_type": content_type,
        "headers": {
            key: value
            for key, value in response.headers.items()
            if key.lower() in {"content-type", "trace-id", "server"}
        },
        "body": parsed,
    }
    return result


def find_status_items(body: Any) -> list[dict[str, Any]]:
    """Best-effort extraction across known Xueqiu response shapes."""
    candidates: list[Any] = []

    if isinstance(body, list):
        candidates.append(body)

    if isinstance(body, dict):
        for key in ("home_timeline", "statuses", "list", "items"):
            candidates.append(body.get(key))
        data = body.get("data")
        if isinstance(data, dict):
            for key in ("home_timeline", "statuses", "list", "items"):
                candidates.append(data.get(key))
            nested_items = data.get("items")
            if isinstance(nested_items, list):
                candidates.append(
                    [
                        item.get("data")
                        for item in nested_items
                        if isinstance(item, dict) and isinstance(item.get("data"), dict)
                    ]
                )
        elif isinstance(data, list):
            candidates.append(data)

    for candidate in candidates:
        if isinstance(candidate, list) and candidate:
            return [item for item in candidate if isinstance(item, dict)]
    return []


def compact_post(item: dict[str, Any]) -> dict[str, Any]:
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    retweeted = item.get("retweeted_status")
    quote = retweeted if isinstance(retweeted, dict) else None
    return {
        "id": item.get("id") or item.get("status_id"),
        "created_at": item.get("created_at"),
        "text": item.get("text"),
        "description": item.get("description"),
        "source": item.get("source"),
        "author": {
            "id": user.get("id"),
            "screen_name": user.get("screen_name"),
        },
        "symbols": item.get("symbols"),
        "reply_count": item.get("reply_count"),
        "retweet_count": item.get("retweet_count"),
        "like_count": item.get("like_count"),
        "has_retweeted_status": quote is not None,
        "top_level_keys": sorted(item.keys()),
    }


def summarize_result(result: dict[str, Any]) -> None:
    body = result["body"]
    items = find_status_items(body)
    print(f"\n[{result['name']}] status={result['status']} ok={result['ok']}")

    if isinstance(body, dict) and "error_code" in body:
        print(f"error_code={body.get('error_code')} error={body.get('error_description')!r}")
        return

    if isinstance(body, dict):
        print(f"top-level keys: {', '.join(sorted(body.keys()))}")
    print(f"detected post count: {len(items)}")

    for index, item in enumerate(items[:3], start=1):
        compact = compact_post(item)
        print(f"\n  sample #{index}:")
        print(json.dumps(compact, ensure_ascii=False, indent=2)[:4000])


async def probe(count: int, headless: bool) -> None:
    if not STATE_FILE.exists():
        raise SystemExit(
            f"Missing {STATE_FILE}. Run `uv run python tools/xueqiu_probe.py login` first."
        )

    async with async_playwright() as playwright:
        browser = await launch_browser(playwright, headless=headless)
        try:
            context = await new_context(browser, use_state=True)
            page = await context.new_page()
            await page.goto(XUEQIU_HOME, wait_until="domcontentloaded")

            stamp = now_stamp()
            all_results = []
            for name, template in ENDPOINTS.items():
                url = template.format(count=count)
                result = await probe_endpoint(page, name, url)
                all_results.append(result)
                summarize_result(result)

            output_path = OUTPUT_DIR / f"probe_{stamp}.json"
            write_json(output_path, all_results)
            print(f"\nSaved full probe responses to {output_path}")
        finally:
            await browser.close()


def response_shape(body: Any) -> dict[str, Any]:
    shape: dict[str, Any] = {"body_type": type(body).__name__}
    if isinstance(body, dict):
        shape["keys"] = sorted(body.keys())
        for key, value in body.items():
            if isinstance(value, list):
                shape[f"{key}_len"] = len(value)
                if value and isinstance(value[0], dict):
                    shape[f"{key}_first_keys"] = sorted(value[0].keys())
            elif isinstance(value, dict):
                shape[f"{key}_keys"] = sorted(value.keys())
    elif isinstance(body, list):
        shape["list_len"] = len(body)
        if body and isinstance(body[0], dict):
            shape["first_keys"] = sorted(body[0].keys())
    return shape


async def discover(headless: bool, wait_ms: int) -> None:
    if not STATE_FILE.exists():
        raise SystemExit(
            f"Missing {STATE_FILE}. Run `uv run python tools/xueqiu_probe.py login` first."
        )

    async with async_playwright() as playwright:
        browser = await launch_browser(playwright, headless=headless)
        try:
            context = await new_context(browser, use_state=True)
            page = await context.new_page()
            results: list[dict[str, Any]] = []

            async def handle_response(response: Any) -> None:
                url = response.url
                if "xueqiu.com" not in url:
                    return
                interesting = (
                    "/statuses/" in url
                    or "/v4/statuses" in url
                    or "/friendships/" in url
                    or "/timeline" in url
                )
                if not interesting:
                    return

                content_type = response.headers.get("content-type", "")
                if "json" not in content_type:
                    return

                try:
                    text = await response.text()
                    body = json.loads(text)
                except Exception:
                    return

                results.append(
                    {
                        "url": url,
                        "path": url.split("?", 1)[0],
                        "status": response.status,
                        "content_type": content_type,
                        "shape": response_shape(body),
                    }
                )

            page.on("response", handle_response)
            await page.goto(XUEQIU_HOME, wait_until="domcontentloaded")
            await page.wait_for_timeout(wait_ms)

            seen: set[tuple[str, int]] = set()
            unique_results = []
            for result in results:
                key = (result["path"], result["status"])
                if key in seen:
                    continue
                seen.add(key)
                unique_results.append(result)

            output_path = OUTPUT_DIR / f"discover_{now_stamp()}.json"
            write_json(output_path, unique_results)
            print(json.dumps(unique_results, ensure_ascii=False, indent=2))
            print(f"\nSaved discovered endpoint shapes to {output_path}")
        finally:
            await browser.close()


def show_saved_samples(path: Path) -> None:
    results = load_json(path)
    if not isinstance(results, list):
        raise SystemExit(f"Unexpected probe output shape in {path}")
    for result in results:
        if isinstance(result, dict):
            summarize_result(result)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Probe Xueqiu following timeline APIs.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    login_parser = subparsers.add_parser("login", help="Open Chrome and save Xueqiu login state.")
    login_parser.add_argument("--headless", action="store_true", help="Run browser headlessly.")

    probe_parser = subparsers.add_parser("probe", help="Probe candidate timeline JSON APIs.")
    probe_parser.add_argument("--count", type=int, default=10, help="Requested item count per endpoint.")
    probe_parser.add_argument("--headless", action="store_true", help="Run browser headlessly.")

    discover_parser = subparsers.add_parser(
        "discover", help="Open Xueqiu and list JSON endpoint shapes observed from the page."
    )
    discover_parser.add_argument("--headless", action="store_true", help="Run browser headlessly.")
    discover_parser.add_argument(
        "--wait-ms", type=int, default=10000, help="Milliseconds to wait for page requests."
    )

    show_parser = subparsers.add_parser("show", help="Summarize a saved probe output JSON file.")
    show_parser.add_argument("path", type=Path)

    return parser.parse_args()


async def async_main() -> None:
    args = parse_args()
    if args.command == "login":
        await save_login_state(headless=args.headless)
    elif args.command == "probe":
        await probe(count=args.count, headless=args.headless)
    elif args.command == "discover":
        await discover(headless=args.headless, wait_ms=args.wait_ms)
    elif args.command == "show":
        show_saved_samples(args.path)


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
