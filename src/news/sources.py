"""Compare the passages seen in successive observations of an article."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from unicodedata import category


@dataclass(frozen=True)
class Passage:
    passage_id: str
    field: Literal["title", "body"]
    text: str


@dataclass(frozen=True)
class Observation:
    document_id: str
    source_version: str
    observed_at: datetime
    passages: tuple[Passage, ...]


def display_text(text: str) -> str:
    if all(char.isprintable() or category(char) == "Zs" for char in text):
        return text
    return repr(text)


def utc_time(value: str) -> datetime:
    time = datetime.fromisoformat(value)
    if time.tzinfo is None:
        raise ValueError("missing timezone in capture timestamp")
    return time.astimezone(UTC)


def changed_passages(current: Observation, history: Iterable[Observation]) -> tuple[Passage, ...]:
    """Return passages for review in source order, keeping the current passage IDs."""
    earlier = [
        o for o in history
        if o.document_id == current.document_id and o.observed_at < current.observed_at
    ]
    if not earlier:
        return current.passages

    previous_time = max(o.observed_at for o in earlier)
    previous_versions = [
        {(p.field, p.text) for p in o.passages}
        for o in earlier if o.observed_at == previous_time
    ]
    # Tied versions have no known order. Only skip text shared by all of them.
    unchanged = set.intersection(*previous_versions)
    return tuple(p for p in current.passages if (p.field, p.text) not in unchanged)
