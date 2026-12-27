"""Store the source material behind each collector observation."""

import hashlib
import json
import sqlite3
import stat
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock

from news.sources import utc_time


APPLICATION_ID = 0x4E455732  # NEW2
SQLITE_HEADER = b"SQLite format 3\0"
UNOWNED_DATABASE = "Choose an empty database or an existing News2.0 database"
database_lock = Lock()


def check_ownership(db: sqlite3.Connection) -> int:
    application = db.execute("PRAGMA application_id").fetchone()[0]
    if application == APPLICATION_ID:
        return application
    if application or db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
        raise ValueError(UNOWNED_DATABASE)
    return application


def database_files(path: Path) -> tuple[Path, ...]:
    return tuple(path.with_name(path.name + suffix) for suffix in ("", "-journal", "-wal", "-shm"))


def read_header(path: Path) -> bytes:
    try:
        with path.open("rb") as file:
            return file.read(72)
    except FileNotFoundError:
        return b""


def check_database_files(path: Path) -> None:
    for location in database_files(path):
        try:
            info = location.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or info.st_nlink > 1:
            raise ValueError(f"Cannot open a linked SQLite file ({location})")
        if location != path and read_header(location).startswith(SQLITE_HEADER):
            raise ValueError(f"SQLite sidecar {location} contains a database")


def check_destination(path: Path) -> None:
    _, journal, wal, _ = database_files(path)
    deadline = time.monotonic() + 1
    while True:
        check_database_files(path)
        header = read_header(path)
        if header.startswith(SQLITE_HEADER) and int.from_bytes(header[68:72]) == APPLICATION_ID:
            return
        if not journal.exists() and not wal.exists():
            break
        if time.monotonic() >= deadline:
            raise ValueError(UNOWNED_DATABASE)
        time.sleep(0.01)

    if header:
        uri = f"{path.as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as existing:
            check_ownership(existing)


@contextmanager
def read_database(path: Path) -> Iterator[sqlite3.Connection]:
    """Read one consistent snapshot while the caller holds database_lock."""
    path = path.parent.resolve(strict=True) / path.name
    check_database_files(path)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if check_ownership(db) != APPLICATION_ID:
            raise ValueError("Expected a News2.0 database")
        yield db


def read_observation(
    db: sqlite3.Connection, capture: str, index: str, locator: str,
) -> sqlite3.Row:
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    row = cursor.execute("""
        SELECT v.article_id, a.source, a.url, c.captured_at, o.observed_at, v.title, v.body AS text
        FROM observations o JOIN captures c ON c.id = o.capture_id
        JOIN article_versions v ON v.id = o.version_id
        JOIN articles a ON a.id = v.article_id
        WHERE o.capture_id = ? AND o.article_index = ?
    """, (capture, index)).fetchone()
    if row is None:
        raise ValueError(f"Unknown observation {locator}")
    if row["observed_at"] is None:
        raise ValueError(f"Unknown retrieval time for {locator}")
    return row


@contextmanager
def open_database(path: Path) -> Iterator[sqlite3.Connection]:
    with database_lock:
        check_destination(path)
        with closing(sqlite3.connect(path)) as db:
            initialize(db)
            yield db


def initialize(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if check_ownership(db) == APPLICATION_ID:
            return

        db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        db.execute("""CREATE TABLE IF NOT EXISTS sources (
            name TEXT PRIMARY KEY NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS captures (
            id TEXT PRIMARY KEY NOT NULL,
            captured_at TEXT NOT NULL,
            coverage_json TEXT NOT NULL,
            manifest_sha256 TEXT NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY,
            source TEXT NOT NULL REFERENCES sources(name),
            url TEXT NOT NULL,
            UNIQUE (source, url)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS article_versions (
            id INTEGER PRIMARY KEY,
            article_id INTEGER NOT NULL REFERENCES articles(id),
            title TEXT NOT NULL,
            body TEXT NOT NULL,
            UNIQUE (article_id, title, body)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS observations (
            capture_id TEXT NOT NULL REFERENCES captures(id),
            article_index INTEGER NOT NULL,
            version_id INTEGER NOT NULL REFERENCES article_versions(id),
            published_at TEXT NOT NULL,
            observed_at TEXT,
            PRIMARY KEY (capture_id, article_index)
        )""")

    busy, pages, copied = db.execute("PRAGMA main.wal_checkpoint(FULL)").fetchone()
    if busy or copied != pages:
        raise sqlite3.OperationalError("Could not checkpoint the News2.0 database")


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
