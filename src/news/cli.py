"""Inspect saved RSS captures without starting the collector."""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from news.sources import Observation, Passage, changed_passages


@dataclass
class Feed:
    observed_at: datetime | None
    articles: list[Observation] = field(default_factory=list)


def utc_time(value: str) -> datetime:
    time = datetime.fromisoformat(value)
    if time.tzinfo is None:
        raise ValueError("missing timezone in capture timestamp")
    return time.astimezone(UTC)


def read_capture(path: Path) -> tuple[str, dict[str, Feed]]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        version = manifest["version"]
        if type(version) is not int or version != 1:
            raise ValueError("unsupported manifest version")
        time = utc_time(manifest["captured_at"])
        feeds = read_feeds(manifest["coverage"])
        if not isinstance(manifest["articles"], list):
            raise ValueError("expected an article list")
        for index, item in enumerate(manifest["articles"]):
            locator = f"{manifest['id']}/articles/{index}"
            add_article(feeds, item, locator)
        return time.strftime("%d %B %Y, %H:%M UTC"), feeds
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        raise ValueError(f"Invalid capture {path} ({error})") from error


def read_feeds(coverage: dict) -> dict[str, Feed]:
    feeds = {}
    for entry in coverage["feeds"]:
        name = entry["name"]
        if not isinstance(name, str) or not name.strip() or not name.isprintable():
            raise ValueError("invalid feed name")
        if name in feeds or entry["status"] not in ("ok", "error"):
            raise ValueError(f"invalid feed record for {name}")
        observed = utc_time(entry["retrieved_at"]) if entry["status"] == "ok" else None
        feeds[name] = Feed(observed)
    if not feeds or coverage.get("planned_feeds", len(feeds)) != len(feeds):
        raise ValueError("incomplete feed list")
    return feeds


def add_article(feeds: dict[str, Feed], item: dict, locator: str) -> None:
    for key in ("source", "url", "title", "text"):
        if not isinstance(item[key], str) or not item[key].strip():
            raise ValueError(f"invalid {key} in {locator}")
    feed = feeds[item["source"]]
    if feed.observed_at is None:
        raise ValueError("article from an unavailable feed")
    feed.articles.append(Observation(
        document_id=json.dumps([item["source"], item["url"]]),
        source_version=locator,
        observed_at=feed.observed_at,
        passages=(Passage("title", "title", item["title"]), Passage("text", "body", item["text"])),
    ))


def count_changes(current: dict[str, Feed], previous: dict[str, Feed]) -> Counter[str]:
    totals = Counter()
    for source, feed in current.items():
        if feed.observed_at is None:
            continue
        prior = previous.get(source)
        if prior is None or prior.observed_at is None or prior.observed_at >= feed.observed_at:
            totals["without a comparison"] += len(feed.articles)
            continue

        history = defaultdict(list)
        for old in prior.articles:
            history[old.document_id].append(old)
        for article in feed.articles:
            versions = history[article.document_id]
            # A feed can list several versions of a URL together. A match with any one counts.
            if not versions:
                totals["newly observed"] += 1
            elif all(changed_passages(article, [old]) for old in versions):
                totals["revised"] += 1
            else:
                totals["unchanged"] += 1
    return totals


def inspect_captures(root: Path) -> None:
    capture_pattern = "[0-9]" * 8 + "-?*"
    paths = sorted(root.glob(f"{capture_pattern}/manifest.json"))
    if not paths:
        raise ValueError(f"No captures found in {root}. Use --captures to choose the archive.")
    current_time, current = read_capture(paths[-1])
    previous_time, previous = read_capture(paths[-2]) if len(paths) > 1 else (None, {})

    print(f"News2.0 · {current_time}")
    print("\nSources")
    width = max(map(len, current))
    for source, feed in current.items():
        count = len(feed.articles)
        label = "1 article" if count == 1 else f"{count} articles"
        print(f"  {source:<{width}}  {label if feed.observed_at else 'unavailable'}")

    available = sum(feed.observed_at is not None for feed in current.values())
    if not available:
        print("\nNo feeds available for comparison.")
    elif previous_time is None:
        print("\nNo previous capture for comparison.")
    else:
        print(f"\nChanges since {previous_time}")
        totals = count_changes(current, previous)
        for label in ("newly observed", "revised", "unchanged"):
            print(f"  {totals[label]} {label}")
        if totals["without a comparison"]:
            print(f"  {totals['without a comparison']} without a comparison")

    print("\nSource coverage")
    noun = "feed" if len(current) == 1 else "feeds"
    print(f"  {available}/{len(current)} {noun} available")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="news")
    commands = parser.add_subparsers(required=True)
    inspect = commands.add_parser("inspect", help="Compare the latest two saved captures")
    inspect.add_argument(
        "--captures", type=Path, default=Path(".news/dogfood/captures"),
        help="Directory containing numbered collector captures (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    try:
        inspect_captures(args.captures)
    except (OSError, ValueError) as error:
        inspect.error(str(error))
