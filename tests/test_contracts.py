import jsonschema
import pytest

from news import schemas


def walk_objects(node):
    if isinstance(node, dict):
        if node.get("type") == "object":
            yield node
        for value in node.values():
            yield from walk_objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from walk_objects(value)


@pytest.mark.parametrize("schema", [schemas.EDIT, schemas.REVIEW], ids=["edit", "review"])
def test_schemas_are_strict_and_valid(schema):
    jsonschema.Draft202012Validator.check_schema(schema)
    for node in walk_objects(schema):
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])


def test_edit_requires_target_op_even_when_null():
    decision = {
        "passage_id": "d1.p1", "decision": "pending", "target_op": None,
        "reason": "The report does not name the bridge.",
    }
    item = {
        "job_id": "d1", "status": "ok", "error": None, "operations": [],
        "passage_decisions": [decision], "agenda_updates": [],
    }
    output = {"schema_version": "edit-v1", "items": [item]}
    jsonschema.validate(output, schemas.EDIT)

    del decision["target_op"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(output, schemas.EDIT)


def test_review_requires_a_source_version_for_each_quote():
    anchor = {"source_version": "sv-1", "passage_id": "d1.p1", "quote": "The bridge closed."}
    item = {
        "job_id": "d1/op1", "status": "ok", "error": None,
        "support": "pass", "identity": "unknown", "novelty": "unknown",
        "reasons": "The closure is explicit, but the bridge is unnamed.", "anchors": [anchor],
    }
    output = {"schema_version": "review-v1", "items": [item]}
    jsonschema.validate(output, schemas.REVIEW)

    del anchor["source_version"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(output, schemas.REVIEW)
