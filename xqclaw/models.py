from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ParsedPost:
    xueqiu_post_id: int
    author_id: int | None
    author_name: str | None
    created_at: int | None
    source: str | None
    title: str | None
    raw_text: str | None
    clean_text: str | None
    symbols: list[dict[str, Any]]
    source_url: str | None
    reply_count: int | None
    retweet_count: int | None
    like_count: int | None
    view_count: int | None
    retweeted_post_id: int | None
    raw_json: dict[str, Any]

