from datetime import UTC, datetime

from news.sources import Observation, Passage, changed_passages


def test_headline_edit_keeps_the_original_body_visible_in_a_batch():
    text = "The city expects the bridge to open on Friday."
    title = Passage("v1.p0", "title", "Bridge update")
    body = Passage("v1.p1", "body", text)
    new_title = Passage("v2.p0", "title", "Bridge Update")
    original = Observation("bridge", "v1", datetime(2026, 12, 1, tzinfo=UTC), (title, body))
    edited = Observation(
        "bridge", "v2", datetime(2026, 12, 2, tzinfo=UTC),
        (new_title, Passage("v2.p1", "body", text)),
    )

    assert changed_passages(original, []) == (title, body)
    assert changed_passages(edited, [original]) == (new_title,)

    batch = [original, edited]
    assert changed_passages(original, batch) == (title, body)
    assert changed_passages(edited, batch) == (new_title,)


def test_a_correction_and_a_return_to_the_original_wording_are_both_visible():
    friday = Passage("v1.p1", "body", "The bridge opens on Friday.")
    monday = Passage("v2.p1", "body", "The bridge opens on Monday.")
    original = Observation("bridge", "v1", datetime(2026, 12, 1, tzinfo=UTC), (friday,))
    correction = Observation("bridge", "v2", datetime(2026, 12, 2, tzinfo=UTC), (monday,))
    restored = Observation("bridge", "v1", datetime(2026, 12, 3, tzinfo=UTC), (friday,))

    batch = [correction, restored, original]
    assert changed_passages(correction, batch) == (monday,)
    assert changed_passages(restored, batch) == (friday,)


def test_matching_text_in_another_article_or_field_does_not_hide_a_passage():
    text = "The road is closed."
    headline = Observation(
        "bridge", "v1", datetime(2026, 12, 1, tzinfo=UTC), (Passage("v1.p0", "title", text),)
    )
    other = Observation(
        "tunnel", "v2", datetime(2026, 12, 2, tzinfo=UTC), (Passage("v2.p1", "body", text),)
    )
    body = Passage("v3.p1", "body", text)
    current = Observation("bridge", "v3", datetime(2026, 12, 3, tzinfo=UTC), (body,))

    assert changed_passages(current, [headline, other]) == (body,)


def test_simultaneous_versions_have_no_assumed_order():
    seen = datetime(2026, 12, 1, tzinfo=UTC)
    friday = Passage("v1.p1", "body", "The bridge opens on Friday.")
    monday = Passage("v2.p1", "body", "The bridge opens on Monday.")
    title = Passage("v1.p0", "title", "Bridge update")
    first = Observation("bridge", "v1", seen, (title, friday))
    second = Observation("bridge", "v2", seen, (Passage("v2.p0", "title", title.text), monday))
    later = Observation("bridge", "v1", datetime(2026, 12, 2, tzinfo=UTC), (title, friday))

    for batch in ([first, second], [second, first]):
        assert changed_passages(first, batch) == first.passages
        assert changed_passages(second, batch) == second.passages
        assert changed_passages(later, batch) == (friday,)
