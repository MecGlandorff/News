"""Store the source material behind each collector observation."""

import hashlib
import json
import sqlite3
from collections import Counter
from datetime import datetime

from news.sources import utc_time


APPLICATION_ID = 0x4E455732  # NEW2


def initialize(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA foreign_keys = ON")
    application, has_tables = db.execute("""
        SELECT application_id, EXISTS(SELECT 1 FROM sqlite_schema) FROM pragma_application_id
    """).fetchone()
    if application == APPLICATION_ID:
        return
    if application or has_tables:
        raise ValueError("Choose an empty database or an existing News2.0 database")

    db.executescript(f"""
        BEGIN;
        PRAGMA application_id = {APPLICATION_ID};

        CREATE TABLE IF NOT EXISTS sources (
            name TEXT PRIMARY KEY NOT NULL
        );
        CREATE TABLE IF NOT EXISTS captures (
            id TEXT PRIMARY KEY NOT NULL,
            captured_at TEXT NOT NULL,
            coverage_json TEXT NOT NULL,
            manifest_sha256 TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY,
            source TEXT NOT NULL REFERENCES sources(name),
            url TEXT NOT NULL,
            UNIQUE (source, url)
        );
        CREATE TABLE IF NOT EXISTS article_versions (
            id INTEGER PRIMARY KEY,
            article_id INTEGER NOT NULL REFERENCES articles(id),
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            UNIQUE (article_id, title, body)
        );
        CREATE TABLE IF NOT EXISTS observations (
            capture_id TEXT NOT NULL REFERENCES captures(id),
            article_index INTEGER NOT NULL,
            version_id INTEGER NOT NULL REFERENCES article_versions(id),
            published_at TEXT NOT NULL,
            observed_at TEXT,
            PRIMARY KEY (capture_id, article_index)
        );
        COMMIT;
    """)


def save_version(db: sqlite3.Connection, item: dict, added: Counter[str]) -> int:
    article = (item["source"], item["url"])
    added["articles"] += db.execute(
        "INSERT INTO articles(source, url) VALUES (?, ?) ON CONFLICT DO NOTHING", article
    ).rowcount
    article_id = db.execute(
        "SELECT id FROM articles WHERE source = ? AND url = ?", article
    ).fetchone()[0]
    version = (article_id, item["title"], item["text"])
    added["versions"] += db.execute(
        """INSERT INTO article_versions(article_id, title, body)
           VALUES (?, ?, ?) ON CONFLICT DO NOTHING""",
        version,
    ).rowcount
    return db.execute(
        "SELECT id FROM article_versions WHERE article_id = ? AND title = ? AND body = ?", version
    ).fetchone()[0]


def save_capture(
    db: sqlite3.Connection, manifest: dict, times: dict[str, datetime | None]
) -> Counter[str]:
    """Commit one complete capture and count only this connection's inserts."""
    added = Counter()
    capture_id = manifest.get("id")
    if not isinstance(capture_id, str) or not capture_id.strip():
        raise ValueError("Missing or invalid capture ID")
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    with db:
        inserted = db.execute(
            """INSERT INTO captures(id, captured_at, coverage_json, manifest_sha256)
               VALUES (?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
            (capture_id, manifest["captured_at"], json.dumps(manifest["coverage"]), digest),
        )
        if not inserted.rowcount:
            saved = db.execute(
                "SELECT manifest_sha256 FROM captures WHERE id = ?", (capture_id,)
            ).fetchone()[0]
            if saved != digest:
                raise ValueError(f"Capture {capture_id} differs from its stored manifest")
            return added
        db.executemany(
            "INSERT INTO sources(name) VALUES (?) ON CONFLICT DO NOTHING",
            ((name,) for name in times),
        )
        for index, item in enumerate(manifest["articles"]):
            try:
                published = utc_time(item.get("published_at"))
            except (TypeError, ValueError, OverflowError) as error:
                raise ValueError(f"Invalid publication time for article {index}") from error
            observed = times[item["source"]]
            version_id = save_version(db, item, added)
            db.execute(
                """INSERT INTO observations
                   (capture_id, article_index, version_id, published_at, observed_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (capture_id, index, version_id, published.isoformat(),
                 observed.isoformat() if observed else None),
            )
    added["captures"] = 1
    added["observations"] = len(manifest["articles"])
    return added
