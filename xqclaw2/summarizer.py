from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from xqclaw2.config import ProviderConfig
from xqclaw2.llm import OpenAICompatibleClient
from xqclaw2.paths import SUMMARY_DIR


PROMPT_VERSION = "xqclaw2-summary-v1"


def format_ms(value: int | None) -> str:
    if value is None:
        return "-"
    seconds = value / 1000 if value > 10_000_000_000 else value
    return datetime.fromtimestamp(seconds).isoformat(timespec="seconds")


def normalize_symbols(symbols_json: str | None) -> list[str]:
    if not symbols_json:
        return []
    try:
        symbols = json.loads(symbols_json)
    except json.JSONDecodeError:
        return []
    result: list[str] = []
    if isinstance(symbols, list):
        for symbol in symbols:
            if not isinstance(symbol, dict):
                continue
            value = symbol.get("symbol") or symbol.get("code") or symbol.get("name")
            if value:
                result.append(str(value))
    return result


def build_summary_messages(
    posts: list[dict[str, Any]],
    period_start: int,
    period_end: int,
    author_filter: list[str] | None = None,
) -> list[dict[str, str]]:
    compact_posts = []
    for post in posts:
        text = (post.get("clean_text") or "").strip()
        if len(text) > 1200:
            text = text[:1200] + "..."
        compact_posts.append(
            {
                "id": post.get("xueqiu_post_id"),
                "author": post.get("author_name"),
                "created_at": format_ms(post.get("created_at")),
                "symbols": normalize_symbols(post.get("symbols_json")),
                "reply_count": post.get("reply_count"),
                "retweet_count": post.get("retweet_count"),
                "like_count": post.get("like_count"),
                "text": text,
                "url": post.get("source_url"),
            }
        )

    system = (
        "你是一个中文投资信息流总结助手。请基于用户关注的雪球帖子做信息整理，"
        "不要编造帖子里没有的信息，不要给出投资建议或买卖指令。"
    )
    user = {
        "period_start": format_ms(period_start),
        "period_end": format_ms(period_end),
        "author_filter": author_filter or [],
        "posts": compact_posts,
        "output_requirements": [
            "用 Markdown 输出。",
            "包含：核心摘要、高频主题/个股、重要作者观点、风险与不确定性、值得回看的原帖。",
            "重要结论后尽量标注作者或帖子 ID。",
            "如果 author_filter 非空，请明确这是指定作者子集总结，不代表全部关注流。",
            "如果帖子数量很少，请明确说明样本有限。",
        ],
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]


def summarize_posts(
    *,
    posts: list[dict[str, Any]],
    period_start: int,
    period_end: int,
    provider_config: ProviderConfig,
    author_filter: list[str] | None = None,
) -> str:
    client = OpenAICompatibleClient(provider_config)
    messages = build_summary_messages(posts, period_start, period_end, author_filter=author_filter)
    response = client.complete(messages)
    return response.text


def write_summary_markdown(
    *,
    summary: str,
    provider: str,
    model: str,
    period_start: int,
    period_end: int,
    summary_id: int,
    author_filter: list[str] | None = None,
    output_dir: Path = SUMMARY_DIR,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"summary_{summary_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    path = output_dir / filename
    header = (
        f"<!-- provider={provider} model={model} "
        f"period_start={format_ms(period_start)} period_end={format_ms(period_end)} "
        f"author_filter={json.dumps(author_filter or [], ensure_ascii=False)} -->\n\n"
    )
    path.write_text(header + summary + "\n", encoding="utf-8")
    return path
