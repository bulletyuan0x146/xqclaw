from __future__ import annotations

import argparse
import asyncio
import time
from datetime import datetime
from pathlib import Path

from xqclaw2.config import ensure_config, get_provider_config, load_config
from xqclaw2.crawler import fetch_home_timeline_pages
from xqclaw2.parser import parse_home_timeline
from xqclaw2.paths import CONFIG_FILE, DB_FILE
from xqclaw2.storage import Storage
from xqclaw2.summarizer import PROMPT_VERSION, summarize_posts, write_summary_markdown


def format_ts(value: int | None) -> str:
    if value is None:
        return "-"
    seconds = value / 1000 if value > 10_000_000_000 else value
    return datetime.fromtimestamp(seconds).isoformat(timespec="seconds")


def load_author_filters(args: argparse.Namespace) -> list[str]:
    authors: list[str] = []
    for author in args.author or []:
        name = author.strip()
        if name:
            authors.append(name)
    if args.author_file:
        for line in args.author_file.read_text(encoding="utf-8").splitlines():
            name = line.strip()
            if not name or name.startswith("#"):
                continue
            authors.append(name)

    unique: list[str] = []
    seen: set[str] = set()
    for author in authors:
        if author in seen:
            continue
        seen.add(author)
        unique.append(author)
    return unique


async def fetch_command(args: argparse.Namespace) -> None:
    with Storage(args.db) as storage:
        run_id = storage.start_fetch_run(source="xueqiu_home_timeline")
        try:
            crawl = await fetch_home_timeline_pages(
                headless=args.headless,
                wait_ms=args.wait_ms,
                max_pages=args.max_pages,
                scroll_pause_ms=args.scroll_pause_ms,
            )
            posts = []
            seen_post_ids: set[int] = set()
            for body in crawl.bodies:
                for post in parse_home_timeline(body):
                    if post.xueqiu_post_id in seen_post_ids:
                        continue
                    seen_post_ids.add(post.xueqiu_post_id)
                    posts.append(post)
            inserted = storage.upsert_posts(posts)
            created_values = [post.created_at for post in posts if post.created_at is not None]
            storage.finish_fetch_run(
                run_id,
                status="success",
                fetched_count=len(posts),
                inserted_count=inserted,
                pages_fetched=crawl.pages_fetched,
                oldest_created_at=min(created_values) if created_values else None,
                newest_created_at=max(created_values) if created_values else None,
                stop_reason=crawl.stop_reason,
            )
        except Exception as error:
            storage.finish_fetch_run(
                run_id,
                status="failed",
                fetched_count=0,
                inserted_count=0,
                stop_reason="error",
                error_message=str(error),
            )
            raise

    print(
        f"Fetched {len(posts)} posts from {crawl.pages_fetched} page(s), "
        f"inserted {inserted} new posts. stop_reason={crawl.stop_reason}"
    )
    print(f"Saved to {args.db}")
    for post in posts[: args.preview]:
        text = (post.clean_text or "").replace("\n", " ")
        if len(text) > 100:
            text = text[:97] + "..."
        print(
            f"- {post.xueqiu_post_id} | {format_ts(post.created_at)} | "
            f"{post.author_name or '-'} | {text}"
        )


def stats_command(args: argparse.Namespace) -> None:
    with Storage(args.db) as storage:
        stats = storage.stats()
        summaries = storage.latest_summaries(limit=5)
    print(f"Database: {args.db}")
    print(f"Posts: {stats['post_count']}")
    print(f"Earliest: {format_ts(stats['earliest_created_at'])}")
    print(f"Latest: {format_ts(stats['latest_created_at'])}")
    if summaries:
        print("Recent summaries:")
        for summary in summaries:
            print(
                f"- #{summary['id']} {summary['provider']}/{summary['model']} "
                f"{format_ts(summary['period_start'])} -> {format_ts(summary['period_end'])}"
            )


def init_config_command(_args: argparse.Namespace) -> None:
    path = ensure_config(CONFIG_FILE)
    print(f"Config ready: {path}")


def providers_command(_args: argparse.Namespace) -> None:
    config = load_config(CONFIG_FILE)
    llm = config.get("llm", {})
    default_provider = llm.get("default_provider")
    providers = llm.get("providers", {})
    print(f"Default provider: {default_provider}")
    for name, provider in providers.items():
        marker = "*" if name == default_provider else "-"
        print(
            f"{marker} {name}: type={provider.get('type', 'openai_compatible')} "
            f"model={provider.get('model')} base_url={provider.get('base_url')} "
            f"api_key_env={provider.get('api_key_env')}"
        )


def authors_command(args: argparse.Namespace) -> None:
    with Storage(args.db) as storage:
        authors = storage.list_authors(search=args.search, limit=args.limit)
    if not authors:
        print("No authors found.")
        return
    for author in authors:
        print(
            f"{author['author_name']}\tposts={author['post_count']}\t"
            f"latest={format_ts(author['latest_created_at'])}\t"
            f"author_id={author['author_id'] or '-'}"
        )


def summarize_command(args: argparse.Namespace) -> None:
    period_end = int(time.time() * 1000)
    period_start = period_end - int(args.since_hours * 60 * 60 * 1000)
    author_filter = load_author_filters(args)
    with Storage(args.db) as storage:
        posts = storage.get_posts_since(period_start, period_end, authors=author_filter)
        if args.max_posts and len(posts) > args.max_posts:
            posts = posts[-args.max_posts :]
        if not posts:
            author_note = f" for author(s): {', '.join(author_filter)}" if author_filter else ""
            print(
                f"No posts found{author_note} between "
                f"{format_ts(period_start)} and {format_ts(period_end)}."
            )
            return

        provider_config = get_provider_config(provider=args.provider, model=args.model)
        try:
            summary = summarize_posts(
                posts=posts,
                period_start=period_start,
                period_end=period_end,
                provider_config=provider_config,
                author_filter=author_filter,
            )
        except RuntimeError as error:
            raise SystemExit(str(error)) from error
        post_ids = [int(post["xueqiu_post_id"]) for post in posts]
        summary_id = storage.save_summary(
            period_start=period_start,
            period_end=period_end,
            provider=provider_config.name,
            model=provider_config.model,
            base_url=provider_config.base_url,
            prompt_version=PROMPT_VERSION,
            author_filter=author_filter,
            post_ids=post_ids,
            summary_markdown=summary,
        )

    path = write_summary_markdown(
        summary=summary,
        provider=provider_config.name,
        model=provider_config.model,
        period_start=period_start,
        period_end=period_end,
        summary_id=summary_id,
        author_filter=author_filter,
    )
    print(
        f"Summarized {len(posts)} posts with {provider_config.name}/{provider_config.model}."
    )
    if author_filter:
        print(f"Author filter: {', '.join(author_filter)}")
    print(f"Saved summary #{summary_id} to {path}")


async def run_command(args: argparse.Namespace) -> None:
    iteration = 0
    while True:
        iteration += 1
        print(f"[{datetime.now().isoformat(timespec='seconds')}] fetch iteration {iteration}")
        await fetch_command(args)

        if args.summarize:
            summarize_args = argparse.Namespace(
                db=args.db,
                since_hours=args.summarize_since_hours,
                max_posts=args.max_summary_posts,
                provider=args.provider,
                model=args.model,
                author=args.author,
                author_file=args.author_file,
            )
            summarize_command(summarize_args)

        if args.max_iterations and iteration >= args.max_iterations:
            break
        await asyncio.sleep(args.interval_minutes * 60)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Xueqiu following-feed crawler MVP.")
    parser.set_defaults(func=None)
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch_parser = subparsers.add_parser("fetch", help="Fetch and store following-feed posts.")
    fetch_parser.add_argument("--db", type=Path, default=DB_FILE, help="SQLite database path.")
    fetch_parser.add_argument("--wait-ms", type=int, default=12000, help="Wait time for XHR capture.")
    fetch_parser.add_argument("--max-pages", type=int, default=3, help="Maximum pages to capture.")
    fetch_parser.add_argument(
        "--scroll-pause-ms", type=int, default=2500, help="Pause after each scroll."
    )
    fetch_parser.add_argument("--preview", type=int, default=5, help="Number of posts to preview.")
    fetch_parser.add_argument("--headless", action=argparse.BooleanOptionalAction, default=True)
    fetch_parser.set_defaults(func=fetch_command)

    stats_parser = subparsers.add_parser("stats", help="Show local database stats.")
    stats_parser.add_argument("--db", type=Path, default=DB_FILE, help="SQLite database path.")
    stats_parser.set_defaults(func=stats_command)

    init_config_parser = subparsers.add_parser("init-config", help="Create local config template.")
    init_config_parser.set_defaults(func=init_config_command)

    providers_parser = subparsers.add_parser("providers", help="List configured LLM providers.")
    providers_parser.set_defaults(func=providers_command)

    authors_parser = subparsers.add_parser("authors", help="List authors stored in SQLite.")
    authors_parser.add_argument("--db", type=Path, default=DB_FILE, help="SQLite database path.")
    authors_parser.add_argument("--search", type=str, default=None, help="Search author names.")
    authors_parser.add_argument("--limit", type=int, default=100, help="Maximum authors to show.")
    authors_parser.set_defaults(func=authors_command)

    summarize_parser = subparsers.add_parser("summarize", help="Summarize recent stored posts.")
    summarize_parser.add_argument("--db", type=Path, default=DB_FILE, help="SQLite database path.")
    summarize_parser.add_argument(
        "--since-hours", type=float, default=24, help="Summarize posts from this many hours back."
    )
    summarize_parser.add_argument("--max-posts", type=int, default=80, help="Max posts to send.")
    summarize_parser.add_argument("--provider", type=str, default=None, help="LLM provider name.")
    summarize_parser.add_argument("--model", type=str, default=None, help="Override provider model.")
    summarize_parser.add_argument(
        "--author",
        action="append",
        default=[],
        help="Author name to include. Can be used multiple times. Exact match.",
    )
    summarize_parser.add_argument(
        "--author-file",
        type=Path,
        default=None,
        help="File with one exact author name per line.",
    )
    summarize_parser.set_defaults(func=summarize_command)

    run_parser = subparsers.add_parser("run", help="Run periodic fetch loop.")
    run_parser.add_argument("--db", type=Path, default=DB_FILE, help="SQLite database path.")
    run_parser.add_argument("--wait-ms", type=int, default=12000, help="Wait time for XHR capture.")
    run_parser.add_argument("--max-pages", type=int, default=3, help="Maximum pages to capture.")
    run_parser.add_argument(
        "--scroll-pause-ms", type=int, default=2500, help="Pause after each scroll."
    )
    run_parser.add_argument("--preview", type=int, default=0, help="Number of posts to preview.")
    run_parser.add_argument("--headless", action=argparse.BooleanOptionalAction, default=True)
    run_parser.add_argument("--interval-minutes", type=float, default=15)
    run_parser.add_argument("--max-iterations", type=int, default=0)
    run_parser.add_argument("--summarize", action="store_true")
    run_parser.add_argument("--summarize-since-hours", type=float, default=24)
    run_parser.add_argument("--max-summary-posts", type=int, default=80)
    run_parser.add_argument("--provider", type=str, default=None)
    run_parser.add_argument("--model", type=str, default=None)
    run_parser.add_argument(
        "--author",
        action="append",
        default=[],
        help="Author name to include in automatic summaries. Exact match.",
    )
    run_parser.add_argument(
        "--author-file",
        type=Path,
        default=None,
        help="File with one exact author name per line for automatic summaries.",
    )
    run_parser.set_defaults(func=run_command)

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if asyncio.iscoroutinefunction(args.func):
        asyncio.run(args.func(args))
    else:
        args.func(args)


if __name__ == "__main__":
    main()
