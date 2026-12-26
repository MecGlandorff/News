"""Compare curated claims with the original passages in two saved captures."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from unicodedata import normalize

import jsonschema

from news import schemas, store
from news.sources import display_text, utc_time


FIELD = {"type": "string", "pattern": r"^\S+( \S+)*\Z"}
EVENT_FILE = schemas.obj(
    id=FIELD, title=FIELD, story=FIELD,
    claims=schemas.arr(schemas.obj(
        topic=FIELD, value=FIELD, corrects={"anyOf": [FIELD, {"type": "null"}]},
        source_version={"type": "string", "pattern": r"^.+/articles/(0|[1-9][0-9]*)\Z"},
        passage_id=schemas.enum("title", "text"), quote={"type": "string", "pattern": r"\S"},
    )),
)


def read_event(path: Path) -> dict:
    event = json.loads(path.read_text(encoding="utf-8"))
    try:
        jsonschema.Draft202012Validator(EVENT_FILE).validate(event)
    except jsonschema.ValidationError as error:
        raise ValueError(f"{error.json_path} {error.message}") from error
    for record in (event, *event["claims"]):
        for key, value in record.items():
            if key != "quote" and isinstance(value, str) and not value.isprintable():
                raise ValueError(f"{key} must contain only printable characters")
    return event


@dataclass(frozen=True)
class Claim:
    topic: str
    value: str
    corrects: str | None = None


@dataclass(frozen=True)
class Report:
    number: int
    capture: str
    claim: Claim
    source: str
    url: str
    locator: str
    quote: str
    captured: datetime
    observed: datetime


def read_report(db: sqlite3.Connection, number: int, item: dict) -> Report:
    version = item["source_version"]
    locator = display_text(version + "/" + item["passage_id"])
    capture, _, index = version.rpartition("/articles/")
    row = db.execute("""
        SELECT c.captured_at, o.observed_at, a.source, a.url, v.title, v.body
        FROM observations o JOIN captures c ON c.id = o.capture_id
        JOIN article_versions v ON v.id = o.version_id
        JOIN articles a ON a.id = v.article_id
        WHERE o.capture_id = ? AND o.article_index = ?
    """, (capture, index)).fetchone()
    if not row:
        raise ValueError(f"Unknown observation {locator}")
    captured, observed, source, url, title, body = row
    if observed is None:
        raise ValueError(f"Unknown retrieval time for {locator}")
    passage = item["passage_id"]
    quote = item["quote"]
    if quote not in {"title": title, "text": body}[passage]:
        raise ValueError(f"Quote missing from {locator}")
    claim = Claim(item["topic"], item["value"], item["corrects"])
    return Report(
        number, capture, claim, source, display_text(url), locator,
        display_text(quote),
        utc_time(captured), utc_time(observed),
    )


def compare_claims(previous: list[Claim], current: list[Claim]) -> list[Claim]:
    """Group matching claims across outlets and keep the explicit correction."""
    for claim in (*previous, *current):
        if claim.value == claim.corrects:
            raise ValueError(f"A correction cannot repeat its own value for {claim.topic}")

    known = {(c.topic, c.value) for c in previous}
    corrected = {(c.topic, c.value) for c in current if c.corrects}
    reported = known | corrected
    changes = []
    for claim in dict.fromkeys(current):
        if claim in previous:
            continue
        if claim.corrects:
            if (claim.topic, claim.corrects) not in known:
                raise ValueError(f"Correction must cite a different previous value for {claim.topic}")
        elif (claim.topic, claim.value) in reported:
            continue
        changes.append(claim)
    return changes


def read_event_with_reports(path: Path, database: Path) -> tuple[dict, list[Report]]:
    with store.database_lock:
        database = database.parent.resolve(strict=True) / database.name
        if any(file.exists() and path.samefile(file) for file in store.database_files(database)):
            raise ValueError("Choose an event file separate from the database and its sidecars")
        event = read_event(path)
        store.check_database_files(database)
        uri = f"{database.as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if store.check_ownership(db) != store.APPLICATION_ID:
                raise ValueError("Expected a News2.0 database")
            reports = [read_report(db, n, item) for n, item in enumerate(event["claims"], 1)]
    return event, reports


def snapshots(reports: list[Report]) -> tuple[list[Report], list[Report]]:
    by_capture = defaultdict(list)
    for report in reports:
        by_capture[report.capture].append(report)
    if len(by_capture) != 2:
        raise ValueError("Select exactly two captures")
    previous, current = sorted(by_capture.values(), key=lambda group: group[0].captured)
    if previous[0].captured == current[0].captured:
        raise ValueError("Select captures with distinct timestamps")
    if max(r.observed for r in previous) >= min(r.observed for r in current):
        raise ValueError("Source retrieval times must advance between captures")
    return previous, current


def references(reports: list[Report], topic: str, value: str, *, correction=None) -> str:
    return ", ".join(
        f"{display_text(r.source)} [{r.number}]" for r in reports
        if r.claim.topic == topic and r.claim.value == value
        and (correction is None or r.claim.corrects == correction)
    )


def show_change(claim: Claim, previous: list[Report], current: list[Report]) -> None:
    topic = claim.topic
    cited = references(current, topic, claim.value, correction=claim.corrects)
    if claim.corrects:
        prior = references(previous, topic, claim.corrects)
        print(f"  Correction · {topic} · {claim.corrects} ({prior}) → {claim.value} ({cited})")
        return

    prior_values = dict.fromkeys(r.claim.value for r in previous if r.claim.topic == topic)
    label = "Unresolved" if prior_values else "New report"
    print(f"  {label} · {topic} · {claim.value} ({cited})")
    for value in prior_values:
        print(f"    Previously reported · {value} ({references(previous, topic, value)})")


def reveals_answer(labels: list[str], reports: list[Report]) -> bool:
    text = normalize("NFKC", "\n".join(labels)).casefold()
    known = {
        term for r in reports for term in (r.source, r.claim.value, r.claim.corrects) if term
    }
    for term in known:
        phrase = normalize("NFKC", " ".join(term.split())).casefold()
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            return True
    return False


def show_event(path: Path, database: Path) -> None:
    event, reports = read_event_with_reports(path, database)
    previous, current = snapshots(reports)
    changes = compare_claims([r.claim for r in previous], [r.claim for r in current])
    baseline = max(r.observed for r in previous)
    cutoff = max(r.observed for r in current)

    print(f"{event['story']} / {event['title']}")
    print(f"\nWhat changed since {baseline.isoformat()}")
    if not changes:
        print("  No new claims in the selected reports.")
    for claim in changes:
        show_change(claim, previous, current)

    previous_claims = {(r.claim.topic, r.claim.value) for r in previous}
    current_claims = dict.fromkeys((r.claim.topic, r.claim.value) for r in current)
    topics_with_new_values = {topic for topic, _ in current_claims.keys() - previous_claims}
    continuing = []
    for topic, count in Counter(topic for topic, _ in current_claims).items():
        if count > 1:
            note = f"  Unresolved · {topic} · different values reported"
            if topic in topics_with_new_values:
                print(note)
            else:
                continuing.append(note)

    print(f"\nCurrent picture at {cutoff.isoformat()}")
    for note in continuing:
        print(note)
    for topic, value in current_claims:
        print(f"  {topic} · {value} — {references(current, topic, value)}")

    if changes:
        topics = list(dict.fromkeys(c.topic for c in changes))
        subject = f"{event['title']} ({event['story']})"
        topic_list = ", ".join(topics)
        labels = [event["title"], event["story"], *topics, subject, topic_list]
        if reveals_answer(labels, reports):
            print("\nWarning · Research question withheld. A label names an outlet or gives a value.")
        else:
            print("\nOpen question")
            print(f"  What did sources report about {subject} by {cutoff.isoformat()}?")
            print(f"  Topics · {topic_list}")

    print("\nEvidence")
    for report in reports:
        print(f"  [{report.number}] {display_text(report.source)} · {report.locator} · {report.url}")
        print(f"      Observed {report.observed.isoformat()} · “{report.quote}”")
