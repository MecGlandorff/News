"""Inspect saved news without starting the collector."""

import argparse
import json
import os
import sqlite3
import stat
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from news import store
from news.events import show_event
from news.sources import Observation, Passage, changed_passages, display_text, utc_time
from news.trace import show_trace


CAPTURE_PATTERN = "[0-9]" * 8 + "-?*"


@dataclass
class Source:
    retrievals: set[datetime] = field(default_factory=set)
    article_times: set[datetime] = field(default_factory=set)
    article_count: int = 0
    observations: list[Observation] = field(default_factory=list)

    @property
    def observed_at(self) -> datetime | None:
        # An empty feed can establish a baseline, but cannot have supplied an article.
        times = self.article_times or self.retrievals
        return next(iter(times)) if len(times) == 1 else None


@dataclass
class Capture:
    manifest: dict
    time: str
    sources: dict[str, Source]
    available: int
    feed_count: int
    invalid: int

    def availability(self) -> str:
        noun = "feed" if self.feed_count == 1 else "feeds"
        return f"{self.available}/{self.feed_count} {noun} available"


def read_capture(path: Path) -> Capture:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        version = manifest["version"]
        if type(version) is not int or version != 1:
            raise ValueError("unsupported manifest version")
        capture = read_coverage(manifest)
        if not isinstance(manifest["articles"], list):
            raise ValueError("expected an article list")
        for index, item in enumerate(manifest["articles"]):
            locator = f"{manifest['id']}/articles/{index}"
            add_article(capture.sources, item, locator)
        return capture
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        raise ValueError(f"Invalid capture {path} ({error})") from error


def read_coverage(manifest: dict) -> Capture:
    time = utc_time(manifest["captured_at"])
    coverage = manifest["coverage"]
    feeds = coverage["feeds"]
    if not feeds or coverage.get("planned_feeds", len(feeds)) != len(feeds):
        raise ValueError("incomplete feed list")
    sources = {}
    available = 0
    for entry in feeds:
        name = entry["name"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("invalid feed name")
        source = sources.setdefault(name, Source())
        if entry["status"] == "ok":
            retrieved = utc_time(entry["retrieved_at"])
            source.retrievals.add(retrieved)
            if entry.get("items") != 0 and (
                entry.get("accepted") != 0 or entry.get("duplicates") != 0
            ):
                source.article_times.add(retrieved)
            available += 1
        elif entry["status"] != "error":
            raise ValueError(f"invalid feed record for {name!r}")
    invalid = coverage["invalid"] if "invalid" in coverage else sum(
        feed.get("invalid", 0) for feed in feeds
    )
    if type(invalid) is not int or invalid < 0:
        raise ValueError("invalid item count must be a nonnegative integer")
    return Capture(
        manifest, time.strftime("%d %B %Y, %H:%M UTC"), sources, available, len(feeds), invalid
    )


def add_article(sources: dict[str, Source], item: dict, locator: str) -> None:
    for key in ("source", "url", "title", "text"):
        if not isinstance(item[key], str) or not item[key].strip():
            raise ValueError(f"invalid {key} in {locator}")
    source = sources[item["source"]]
    if not source.retrievals:
        raise ValueError("article from an unavailable feed")
    source.article_count += 1
    observed_at = source.observed_at
    if observed_at is None:
        return
    source.observations.append(Observation(
        document_id=json.dumps([item["source"], item["url"]]),
        source_version=locator,
        observed_at=observed_at,
        passages=(Passage("title", "title", item["title"]), Passage("text", "body", item["text"])),
    ))


def count_changes(current: dict[str, Source], previous: dict[str, Source]) -> Counter[str]:
    totals = Counter()
    for name, source in current.items():
        prior = previous.get(name)
        if prior is None or not prior.retrievals:
            totals["no previous observation"] += source.article_count
            continue
        previous_time = prior.observed_at
        current_time = source.observed_at
        if previous_time is None or current_time is None:
            totals["ambiguous retrieval time"] += source.article_count
            continue
        if previous_time >= current_time:
            totals["retrieval time did not advance"] += source.article_count
            continue

        history = defaultdict(list)
        for old in prior.observations:
            history[old.document_id].append(old)
        for article in source.observations:
            versions = history[article.document_id]
            # A feed can list several versions of a URL together. A match with any one counts.
            if not versions:
                totals["newly observed"] += 1
            elif all(changed_passages(article, [old]) for old in versions):
                totals["revised"] += 1
            else:
                totals["unchanged"] += 1
    return totals


def capture_paths(root: Path) -> list[Path]:
    paths = sorted(root.glob(f"{CAPTURE_PATTERN}/manifest.json"))
    if not paths:
        raise ValueError(f"No captures found in {root}. Use --captures to choose the archive.")
    return paths


def inspect_captures(root: Path) -> None:
    paths = capture_paths(root)
    current = read_capture(paths[-1])
    previous = read_capture(paths[-2]) if len(paths) > 1 else None

    print(f"News2.0 · {current.time}")
    print("\nSources")
    rows = [(display_text(name), source) for name, source in current.sources.items()]
    width = max(len(name) for name, _ in rows)
    for name, source in rows:
        count = source.article_count
        label = "1 article" if count == 1 else f"{count} articles"
        print(f"  {name:<{width}}  {label if source.retrievals else 'unavailable'}")

    if not current.available:
        print("\nNo feeds available for comparison.")
    elif previous is None:
        print("\nNo previous capture for comparison.")
    else:
        print(f"\nChanges since {previous.time}")
        totals = count_changes(current.sources, previous.sources)
        for label in ("newly observed", "revised", "unchanged"):
            print(f"  {totals[label]} {label}")
        for reason in (
            "no previous observation", "ambiguous retrieval time", "retrieval time did not advance",
        ):
            if totals[reason]:
                print(f"  {totals[reason]} without a comparison ({reason})")

    print("\nSource coverage")
    print(f"  {current.availability()}")
    if previous and previous.available < previous.feed_count:
        print(f"  Previous capture had {previous.availability()}")
    for label, capture in (("Current", current), ("Previous", previous)):
        if capture and capture.invalid:
            noun = "item" if capture.invalid == 1 else "items"
            print(f"  {label} capture has incomplete coverage ({capture.invalid} invalid {noun})")


def aliases_capture(archive: Path, target: Path) -> bool:
    files = store.database_files(target)
    destinations = set()
    for path in (*target.parents, *files):
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        destinations.add((info.st_dev, info.st_ino))

    pending = list(archive.glob(CAPTURE_PATTERN))
    visited = set()
    while pending:
        path = pending.pop()
        if path.is_symlink():
            resolved = os.path.realpath(path)
            if any(file.is_relative_to(resolved) for file in files):
                return True
        if not path.exists():
            continue
        info = path.stat()
        key = (info.st_dev, info.st_ino)
        if key in destinations:
            return True
        if key in visited or not stat.S_ISDIR(info.st_mode):
            continue
        visited.add(key)
        with os.scandir(path) as entries:
            for entry in entries:
                if entry.is_symlink() or entry.is_dir():
                    pending.append(Path(entry.path))
    return False


def database_path(root: Path, database: Path) -> Path:
    archive = root.resolve()
    target = database.resolve()
    parents = (*database.absolute().parents, *target.parents)
    inside_capture = any(
        p.match(CAPTURE_PATTERN) and p.parent.is_dir() and p.parent.samefile(archive)
        for p in parents
    )
    if inside_capture or aliases_capture(archive, target):
        raise ValueError("Choose a database outside the numbered captures")
    return target


def import_captures(root: Path, database: Path) -> None:
    paths = capture_paths(root)
    database = database_path(root, database)
    database.parent.mkdir(parents=True, exist_ok=True)
    with store.open_database(database) as db:
        added = Counter()
        for path in paths:
            capture = read_capture(path)
            times = {name: source.observed_at for name, source in capture.sources.items()}
            try:
                added.update(store.save_capture(db, capture.manifest, times))
            except (ValueError, sqlite3.Error) as error:
                raise ValueError(f"Cannot import {path} ({error})") from error
    for label, key in (
        ("Captures imported", "captures"), ("Articles", "articles"),
        ("Article versions", "versions"), ("Observations", "observations"),
    ):
        print(f"{label:<24}{added[key]:,}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="news")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="Compare the latest two saved captures")
    ingest = commands.add_parser("import", help="Store saved captures in SQLite")
    event = commands.add_parser("event", help="Compare claims about one event across two captures")
    event.add_argument("file", type=Path, help="Event file with claims and quoted evidence")
    trace = commands.add_parser("trace", help="Compare one saved article with its earlier wording")
    trace.add_argument("locator", help="Source version or evidence reference from news event")
    trace.add_argument("--db", type=Path, required=True, help="SQLite database containing the reference")
    for command in (inspect, ingest):
        command.add_argument(
            "--captures", type=Path, default=Path(".news/dogfood/captures"),
            help="Directory containing numbered collector captures (default: %(default)s)",
        )
    for command in (ingest, event):
        command.add_argument(
            "--db", type=Path, default=Path(".news/stories.db"),
            help="SQLite database for source observations (default: %(default)s)",
        )
    args = parser.parse_args(argv)
    try:
        if args.command == "event":
            show_event(args.file, args.db)
        elif args.command == "trace":
            show_trace(args.db, args.locator)
        elif args.command == "import":
            import_captures(args.captures, args.db)
        else:
            inspect_captures(args.captures)
    except (OSError, ValueError, sqlite3.Error) as error:
        commands.choices[args.command].error(display_text(str(error)))
