from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from typing import Any

from xqclaw2.models import ParsedPost


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"br", "p", "div"}:
            self.parts.append("\n")

    def text(self) -> str:
        return "".join(self.parts)


def clean_html_text(value: str | None) -> str | None:
    if not value:
        return None

    parser = TextExtractor()
    parser.feed(value)
    text = html.unescape(parser.text())
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    return text or None


def extract_symbols(item: dict[str, Any]) -> list[dict[str, Any]]:
    symbols: list[dict[str, Any]] = []

    stock_list = item.get("stock_list")
    if isinstance(stock_list, list):
        for stock in stock_list:
            if isinstance(stock, dict):
                symbols.append(stock)

    symbol_id = item.get("symbol_id")
    topic_symbol = item.get("topic_symbol")
    for symbol in (symbol_id, topic_symbol):
        if isinstance(symbol, str) and symbol:
            symbols.append({"symbol": symbol})

    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for symbol in symbols:
        key = str(symbol.get("symbol") or symbol.get("code") or symbol)
        if key in seen:
            continue
        seen.add(key)
        unique.append(symbol)
    return unique


def build_source_url(item: dict[str, Any]) -> str | None:
    target = item.get("target")
    if isinstance(target, str) and target:
        if target.startswith("http"):
            return target
        return f"https://xueqiu.com{target}"

    user_id = item.get("user_id")
    post_id = item.get("id")
    if user_id and post_id:
        return f"https://xueqiu.com/{user_id}/{post_id}"
    return None


def parse_post(item: dict[str, Any]) -> ParsedPost | None:
    post_id = item.get("id")
    if not isinstance(post_id, int):
        return None

    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    retweeted = item.get("retweeted_status")
    raw_text = item.get("description") or item.get("text")
    clean_text = clean_html_text(raw_text if isinstance(raw_text, str) else None)
    title = item.get("title") or item.get("rawTitle")

    return ParsedPost(
        xueqiu_post_id=post_id,
        author_id=user.get("id") if isinstance(user.get("id"), int) else item.get("user_id"),
        author_name=user.get("screen_name") if isinstance(user.get("screen_name"), str) else None,
        created_at=item.get("created_at") if isinstance(item.get("created_at"), int) else None,
        source=item.get("source") if isinstance(item.get("source"), str) else None,
        title=title if isinstance(title, str) else None,
        raw_text=raw_text if isinstance(raw_text, str) else None,
        clean_text=clean_text,
        symbols=extract_symbols(item),
        source_url=build_source_url(item),
        reply_count=item.get("reply_count") if isinstance(item.get("reply_count"), int) else None,
        retweet_count=item.get("retweet_count") if isinstance(item.get("retweet_count"), int) else None,
        like_count=item.get("like_count") if isinstance(item.get("like_count"), int) else None,
        view_count=item.get("view_count") if isinstance(item.get("view_count"), int) else None,
        retweeted_post_id=(
            retweeted.get("id")
            if isinstance(retweeted, dict) and isinstance(retweeted.get("id"), int)
            else None
        ),
        raw_json=item,
    )


def parse_home_timeline(body: dict[str, Any]) -> list[ParsedPost]:
    items = body.get("home_timeline")
    if not isinstance(items, list):
        return []
    posts: list[ParsedPost] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        post = parse_post(item)
        if post is not None:
            posts.append(post)
    return posts

