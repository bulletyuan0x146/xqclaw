from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any

from xqclaw2.models import ParsedPost


SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    xueqiu_post_id INTEGER NOT NULL UNIQUE,
    author_id INTEGER,
    author_name TEXT,
    created_at INTEGER,
    source TEXT,
    title TEXT,
    raw_text TEXT,
    clean_text TEXT,
    symbols_json TEXT NOT NULL DEFAULT '[]',
    source_url TEXT,
    reply_count INTEGER,
    retweet_count INTEGER,
    like_count INTEGER,
    view_count INTEGER,
    retweeted_post_id INTEGER,
    raw_json TEXT NOT NULL,
    fetched_at INTEGER NOT NULL DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_posts_created_at ON posts(created_at);
CREATE INDEX IF NOT EXISTS idx_posts_author_id ON posts(author_id);

CREATE TABLE IF NOT EXISTS fetch_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at INTEGER NOT NULL DEFAULT (unixepoch()),
    finished_at INTEGER,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    fetched_count INTEGER NOT NULL DEFAULT 0,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    oldest_created_at INTEGER,
    newest_created_at INTEGER,
    stop_reason TEXT,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_start INTEGER NOT NULL,
    period_end INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    base_url TEXT,
    prompt_version TEXT NOT NULL,
    author_filter_json TEXT NOT NULL DEFAULT '[]',
    post_ids_json TEXT NOT NULL,
    summary_markdown TEXT NOT NULL,
    created_at INTEGER NOT NULL DEFAULT (unixepoch())
);

CREATE INDEX IF NOT EXISTS idx_summaries_period ON summaries(period_start, period_end);
"""

MIGRATIONS = [
    "ALTER TABLE fetch_runs ADD COLUMN pages_fetched INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE fetch_runs ADD COLUMN oldest_created_at INTEGER",
    "ALTER TABLE fetch_runs ADD COLUMN newest_created_at INTEGER",
    "ALTER TABLE fetch_runs ADD COLUMN stop_reason TEXT",
    "ALTER TABLE summaries ADD COLUMN author_filter_json TEXT NOT NULL DEFAULT '[]'",
]


class Storage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.db_path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)
        self.apply_migrations()
        self.connection.commit()

    def apply_migrations(self) -> None:
        for statement in MIGRATIONS:
            try:
                self.connection.execute(statement)
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error).lower():
                    raise

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "Storage":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def start_fetch_run(self, source: str) -> int:
        cursor = self.connection.execute(
            "INSERT INTO fetch_runs (status, source) VALUES (?, ?)",
            ("running", source),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def finish_fetch_run(
        self,
        run_id: int,
        *,
        status: str,
        fetched_count: int,
        inserted_count: int,
        pages_fetched: int = 0,
        oldest_created_at: int | None = None,
        newest_created_at: int | None = None,
        stop_reason: str | None = None,
        error_message: str | None = None,
    ) -> None:
        self.connection.execute(
            """
            UPDATE fetch_runs
            SET finished_at = unixepoch(),
                status = ?,
                pages_fetched = ?,
                fetched_count = ?,
                inserted_count = ?,
                oldest_created_at = ?,
                newest_created_at = ?,
                stop_reason = ?,
                error_message = ?
            WHERE id = ?
            """,
            (
                status,
                pages_fetched,
                fetched_count,
                inserted_count,
                oldest_created_at,
                newest_created_at,
                stop_reason,
                error_message,
                run_id,
            ),
        )
        self.connection.commit()

    def upsert_posts(self, posts: list[ParsedPost]) -> int:
        inserted = 0
        for post in posts:
            before = self.connection.total_changes
            data = asdict(post)
            self.connection.execute(
                """
                INSERT OR IGNORE INTO posts (
                    xueqiu_post_id,
                    author_id,
                    author_name,
                    created_at,
                    source,
                    title,
                    raw_text,
                    clean_text,
                    symbols_json,
                    source_url,
                    reply_count,
                    retweet_count,
                    like_count,
                    view_count,
                    retweeted_post_id,
                    raw_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["xueqiu_post_id"],
                    data["author_id"],
                    data["author_name"],
                    data["created_at"],
                    data["source"],
                    data["title"],
                    data["raw_text"],
                    data["clean_text"],
                    json.dumps(data["symbols"], ensure_ascii=False),
                    data["source_url"],
                    data["reply_count"],
                    data["retweet_count"],
                    data["like_count"],
                    data["view_count"],
                    data["retweeted_post_id"],
                    json.dumps(data["raw_json"], ensure_ascii=False),
                ),
            )
            if self.connection.total_changes > before:
                inserted += 1
        self.connection.commit()
        return inserted

    def get_posts_since(
        self,
        since_ms: int,
        until_ms: int | None = None,
        authors: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        params: list[Any] = [since_ms]
        conditions = ["created_at >= ?"]
        if until_ms is not None:
            conditions.append("created_at <= ?")
            params.append(until_ms)
        if authors:
            placeholders = ", ".join("?" for _ in authors)
            conditions.append(f"author_name IN ({placeholders})")
            params.extend(authors)

        where_clause = " AND ".join(conditions)
        query = f"""
            SELECT *
            FROM posts
            WHERE {where_clause}
            ORDER BY created_at ASC
        """
        rows = self.connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def list_authors(self, search: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        params: list[Any] = []
        where_clause = "author_name IS NOT NULL AND author_name != ''"
        if search:
            where_clause += " AND author_name LIKE ?"
            params.append(f"%{search}%")
        params.append(limit)
        rows = self.connection.execute(
            f"""
            SELECT
                author_name,
                author_id,
                COUNT(*) AS post_count,
                MAX(created_at) AS latest_created_at
            FROM posts
            WHERE {where_clause}
            GROUP BY author_name, author_id
            ORDER BY latest_created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def save_summary(
        self,
        *,
        period_start: int,
        period_end: int,
        provider: str,
        model: str,
        base_url: str | None,
        prompt_version: str,
        author_filter: list[str],
        post_ids: list[int],
        summary_markdown: str,
    ) -> int:
        cursor = self.connection.execute(
            """
            INSERT INTO summaries (
                period_start,
                period_end,
                provider,
                model,
                base_url,
                prompt_version,
                author_filter_json,
                post_ids_json,
                summary_markdown
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                period_start,
                period_end,
                provider,
                model,
                base_url,
                prompt_version,
                json.dumps(author_filter, ensure_ascii=False),
                json.dumps(post_ids, ensure_ascii=False),
                summary_markdown,
            ),
        )
        self.connection.commit()
        return int(cursor.lastrowid)

    def latest_summaries(self, limit: int = 5) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT id, period_start, period_end, provider, model, created_at
            FROM summaries
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def stats(self) -> dict[str, int | None]:
        row = self.connection.execute(
            """
            SELECT
                COUNT(*) AS post_count,
                MIN(created_at) AS earliest_created_at,
                MAX(created_at) AS latest_created_at
            FROM posts
            """
        ).fetchone()
        return dict(row)
