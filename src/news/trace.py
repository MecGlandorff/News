"""Trace one saved article as it was known at a particular retrieval."""

import re
import sqlite3
from pathlib import Path

from news import store
from news.sources import Observation, Passage, changed_passages, display_text, utc_time


_NOTICE = re.compile(
    r"\b(?:correctie(?: van de redactie)?[.:\s]+in (?:een eerdere|de eerste|een vorige) versie|"
    r"correction[.:\s]+(?:an earlier|a previous|the first) version)\b",
    re.IGNORECASE,
)


def read_history(
    db: sqlite3.Connection, locator: str,
) -> tuple[str, str, Observation, list[Observation], int]:
    match = re.fullmatch(r"(.+)/articles/(0|[1-9][0-9]{0,18})(?:/title|/text)?", locator)
    if not match or int(match[2]) > 2**63 - 1:
        raise ValueError("Expected <capture-id>/articles/<index> with optional /title or /text")
    entry = db.execute("""
        SELECT a.id, a.source, a.url, c.captured_at, o.observed_at
        FROM observations o JOIN captures c ON c.id=o.capture_id
        JOIN article_versions v ON v.id=o.version_id JOIN articles a ON a.id=v.article_id
        WHERE o.capture_id=? AND o.article_index=?
    """, (match[1], int(match[2]))).fetchone()
    if not entry:
        raise ValueError(f"Unknown observation {locator}")
    article, source, url, captured_at, observed_at = entry
    if observed_at is None:
        raise ValueError(f"Unknown retrieval time for {locator}")
    cutoff = utc_time(captured_at)
    time = utc_time(observed_at)
    rows = db.execute("""
        SELECT o.capture_id, o.article_index, c.captured_at, o.observed_at, v.title, v.body
        FROM observations o JOIN captures c ON c.id=o.capture_id
        JOIN article_versions v ON v.id=o.version_id
        WHERE v.article_id=? ORDER BY o.capture_id, o.article_index
    """, (article,))
    known = {}
    unordered = 0
    for capture, index, stamp, seen, title, body in rows:
        if utc_time(stamp) > cutoff:
            continue
        if seen is None:
            unordered += 1
            continue
        retrieved = utc_time(seen)
        if retrieved > time:
            continue
        version = f"{capture}/articles/{index}"
        known[version] = Observation(
            str(article), version, retrieved,
            (Passage("title", "title", title), Passage("text", "body", body)),
        )
    current = known[f"{match[1]}/articles/{match[2]}"]
    return source, url, current, list(known.values()), unordered


def show_source(label: str, item: Observation) -> None:
    print(f"\n{label} · retrieved {item.observed_at.isoformat()}")
    print(display_text(item.source_version))
    for passage in item.passages:
        print(f"{passage.passage_id} · {display_text(passage.text)}")


def latest_group(rows: list[Observation]) -> list[Observation]:
    last = max((row.observed_at for row in rows), default=None)
    return [row for row in rows if row.observed_at == last]


def show_trace(database: Path, locator: str) -> None:
    with store.database_lock, store.read_database(database) as db:
        source, url, current, history, unordered = read_history(db, locator)
    earlier = [row for row in history if row.observed_at < current.observed_at]
    parallel = [row for row in history if row != current and row.observed_at == current.observed_at]
    previous = latest_group(earlier)
    identical = latest_group([row for row in earlier if row.passages == current.passages])
    changed = changed_passages(current, previous)
    origins = {}
    if not previous:
        state = "First observation in ordered history"
    elif not changed:
        state = "Repeated source"
    elif any(row.passages == current.passages for row in previous):
        state = "Previously observed alternative"
    elif identical:
        state = "Earlier version reappeared"
        origins["Previously identical source"] = identical
    else:
        state = "Revised source"
        for field in changed:
            matches = latest_group([row for row in earlier if field in row.passages])
            if matches:
                origins[f"Earlier match for {field.passage_id}"] = matches

    print(f"What changed · {state}")
    if any(row.passages != current.passages for row in parallel):
        print("Different versions at the same retrieval time · order unknown")
    if previous:
        label = "Changed fields"
        if len({row.passages for row in previous}) > 1:
            label = "Fields differing from an earlier alternative"
        print(label + " · " + (", ".join(p.passage_id for p in changed) or "none"))
    if unordered:
        print(f"Unordered observations · {unordered}. Treat the history as incomplete.")
    else:
        new_fields = [p.passage_id for p in changed if not any(p in row.passages for row in earlier)]
        print("New text in this history · " + (", ".join(new_fields) or "none"))
    for passage in current.passages:
        notice = _NOTICE.search(passage.text)
        if notice:
            wording = passage.text[notice.start():]
            excerpt = wording[:400] + ("…" if len(wording) > 400 else "")
            print(f"Possible editorial notice · {passage.passage_id} · {display_text(excerpt)}")
    for label, rows in origins.items():
        print(label + " · " + ", ".join(display_text(row.source_version) for row in rows))
    print(f"{display_text(source)} · {display_text(url)}")
    show_source("Current source", current)
    for row in parallel:
        show_source("Parallel observation", row)
    for row in previous:
        show_source("Earlier source", row)
