"""JSON schemas for editorial proposals and reviews.

Each object lists every field as required and rejects additional fields.
Nullable fields represent missing values explicitly.
"""

from __future__ import annotations

from typing import Any


def obj(**props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props),
            "additionalProperties": False}


def arr(items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": items}


def text(nullable: bool = False) -> dict[str, Any]:
    return {"type": ["string", "null"]} if nullable else {"type": "string"}


def enum(*values: str) -> dict[str, Any]:
    return {"type": "string", "enum": list(values)}


def envelope(version: str, item: dict[str, Any]) -> dict[str, Any]:
    return obj(schema_version=enum(version), items=arr(item))


SCORE = {"type": "integer", "enum": [0, 1, 2, 3]}
STATUS = enum("ok", "error")
PRECISION = enum("day", "week", "month", "year", "unknown")
CHANGE_KIND = enum("wereldontwikkeling", "nieuw_bekend", "broncorrectie", "bronaanvulling",
                   "redactioneel")

IDENTITY = obj(
    type=text(),
    actors=arr(text()),
    objects=arr(text()),
    place=text(nullable=True),
    event_from=text(nullable=True),
    event_until=text(nullable=True),
    identifiers=arr(text()),
    exclusions=arr(text()),
    unknown=arr(text()),
)

ANCHOR = obj(source_version=text(), passage_id=text(), quote=text())

EDIT = envelope("edit-v1", obj(
    job_id=text(),
    status=STATUS,
    error=text(nullable=True),
    operations=arr(obj(
        op_id=text(),
        op=enum("create_page", "add_block", "add_link"),
        page_ref=text(),
        base_revision=text(nullable=True),
        page={"anyOf": [obj(kind=enum("event", "story"), title=text(), identity=IDENTITY),
                        {"type": "null"}]},
        block={"anyOf": [obj(
            local_block_id=text(),
            change_kind=CHANGE_KIND,
            text=text(),
            event_from=text(nullable=True),
            event_until=text(nullable=True),
            precision=PRECISION,
            attribution=text(nullable=True),
            anchors=arr(ANCHOR),
            identity_evidence=obj(shared_reference=text(nullable=True), matching=arr(text()),
                                  unknown=arr(text())),
            novelty=obj(outcome=enum("new_information", "repeat", "correction", "uncertain"),
                        compared_blocks=arr(text())),
            significance=obj(impact=SCORE, reach=SCORE, urgency=SCORE, profile=SCORE,
                             reason=text()),
        ), {"type": "null"}]},
        link={"anyOf": [obj(
            target_page_ref=text(),
            type=enum("possible_relation", "part_of_story", "shared_actor", "corrects"),
            status=enum("mogelijk", "bevestigd"),
            evidence=arr(ANCHOR),
            missing=text(),
        ), {"type": "null"}]},
    )),
    passage_decisions=arr(obj(
        passage_id=text(),
        decision=enum("placed", "repeat", "analysis", "unusable", "pending"),
        target_op=text(nullable=True),
        reason=text(),
    )),
    agenda_updates=arr(obj(
        page_ref=text(),
        question=text(),
        closing_criterion=text(),
        expected_date=text(nullable=True),
        neutral_query=text(),
        counter_query=text(),
        languages=arr(text()),
    )),
))

REVIEW = envelope("review-v1", obj(
    job_id=text(),
    status=STATUS,
    error=text(nullable=True),
    support=enum("pass", "fail", "unknown"),
    identity=enum("pass", "fail", "unknown", "not_applicable"),
    novelty=enum("pass", "fail", "unknown"),
    reasons=text(),
    anchors=arr(ANCHOR),
))
