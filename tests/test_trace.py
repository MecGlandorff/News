import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from news.cli import main

from capture_examples import article, capture


URL = "https://daily.example/bridge"
BRIDGE = Path(__file__).resolve().parents[1] / "examples" / "bridge"


def test_trace_opens_the_exact_evidence_reference_printed_by_event(tmp_path, capsys):
    db = tmp_path / "stories.db"
    main(["import", "--captures", str(BRIDGE / "captures"), "--db", str(db)])
    main(["event", str(BRIDGE / "event.json"), "--db", str(db)])
    reference = "00000019-example/articles/0/text"
    assert reference in capsys.readouterr().out
    before = db.read_bytes()

    main(["trace", reference, "--db", str(db)])

    output = capsys.readouterr().out
    assert output.index("What changed") < output.index("Current source") < output.index("Earlier source")
    assert "Changed fields · text" in output
    assert "Daily · https://wire.example/east" in output
    assert "Police correct the East Bridge injury count from 12 to 15." in output
    assert "00000018-example/articles/0" in output
    assert "Police report 12 injured at East Bridge." in output
    assert "West Bridge" not in output
    assert db.read_bytes() == before


def test_only_trace_requires_an_explicit_database(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(["import", "--captures", str(BRIDGE / "captures")])
    main(["event", str(BRIDGE / "event.json")])
    reference = "00000019-example/articles/0/text"
    assert reference in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        main(["trace", reference])

    failed = capsys.readouterr()
    assert exc.value.code == 2 and not failed.out
    assert "required: --db" in failed.err


def imported(root, capsys):
    db = root / "stories.db"
    main(["import", "--captures", str(root), "--db", str(db)])
    capsys.readouterr()
    return db


def trace(db, reference, capsys):
    main(["trace", reference, "--db", str(db)])
    return capsys.readouterr().out


def test_a_repeat_is_distinct_from_a_first_observation_and_an_earlier_alternative(tmp_path, capsys):
    a = article(URL, "Five injured.")
    b = article(URL, "Four injured.")
    capture(tmp_path, 17, [dict(a, source="Another", text="Other outlet")], feeds={"Another": "ok"})
    capture(tmp_path, 18, [a, b])
    capture(tmp_path, 19, [b])
    capture(tmp_path, 20, [b])
    db = imported(tmp_path, capsys)

    first = trace(db, "00000018-example/articles/0/title", capsys)
    assert "First observation" in first and "Other outlet" not in first
    assert "Parallel observation" in first and "00000018-example/articles/1" in first
    assert "Earlier source" not in first
    previous = trace(db, "00000019-example/articles/0", capsys)
    assert "Previously observed alternative" in previous
    assert "Fields differing from an earlier alternative · text" in previous
    assert "Changed fields ·" not in previous
    assert previous.count("Earlier source") == 2
    assert "Five injured." in previous and "Four injured." in previous
    repeat = trace(db, "00000020-example/articles/0", capsys)
    assert "Repeated source" in repeat and "Changed fields · none" in repeat
    assert "Five injured." not in repeat


def test_a_return_points_to_the_last_identical_copy_before_the_edit(tmp_path, capsys):
    for day, title in [(17, "Open"), (18, "Open"), (19, "Closed"), (20, "Open")]:
        capture(tmp_path, day, [article(URL, "See schedule.", title=title)])
    output = trace(imported(tmp_path, capsys), "00000020-example/articles/0", capsys)

    assert "Earlier version reappeared" in output
    assert "Changed fields · title" in output and "New text in this history · none" in output
    assert "Previously identical source · 00000018-example/articles/0" in output
    assert "00000019-example/articles/0" in output and "00000017-example" not in output


def test_a_recombined_headline_links_to_its_old_wording(tmp_path, capsys):
    for day, title, body in [(17, "Bridge", "Five"), (18, "Update", "Three"), (19, "Bridge", "Three")]:
        capture(tmp_path, day, [article(URL, body, title=title)])

    output = trace(imported(tmp_path, capsys), "00000019-example/articles/0", capsys)

    assert "Revised source" in output and "New text in this history · none" in output
    assert "Earlier match for title · 00000017-example/articles/0" in output
    assert "Previously identical source" not in output


def test_a_gap_in_the_order_cannot_establish_new_wording(tmp_path, capsys):
    second_feed = {"name": "Daily", "status": "ok", "retrieved_at": "2026-12-17T09:00:00Z"}
    capture(tmp_path, 17, [article(URL, "Unknown order.")], extra_feeds=[second_feed])
    capture(tmp_path, 18, [article(URL, "Known.")])
    capture(tmp_path, 19, [article(URL, "Later capture.")], retrieved_at="2026-12-18T07:00:00Z")
    db = imported(tmp_path, capsys)
    output = trace(db, "00000018-example/articles/0", capsys)

    assert "Unordered observations · 1" in output and "New text in this history" not in output
    assert "Unknown order." not in output and "Later capture." not in output
    with pytest.raises(SystemExit) as error:
        main(["trace", "00000017-example/articles/0", "--db", str(db)])
    failed = capsys.readouterr()
    assert error.value.code == 2 and not failed.out
    assert "Unknown retrieval time for 00000017-example/articles/0" in failed.err


@pytest.mark.parametrize(("title", "body", "field"), [
    ("Correctie: in een eerdere versie stond vijf", "Drie gewonden.", "title"),
    ("Road closed", "Correction. An earlier version gave the wrong road.", "text"),
])
def test_an_editorial_notice_can_already_exist_in_the_first_copy(tmp_path, capsys, title, body, field):
    for day in (18, 19):
        capture(tmp_path, day, [article(URL, body, title=title)])
    db = imported(tmp_path, capsys)
    first = trace(db, "00000018-example/articles/0", capsys)
    repeat = trace(db, "00000019-example/articles/0", capsys)
    for output in (first, repeat):
        assert f"Possible editorial notice · {field}" in output
    assert "Earlier source" not in first and "Repeated source" in repeat


def test_a_later_retrieval_from_an_overlapping_capture_cannot_affect_the_trace(tmp_path, capsys):
    capture(tmp_path, 16, [article(URL, "First report.")])
    capture(tmp_path, 17, [article(URL, "Future report.")], retrieved_at="2026-12-18T08:01:00Z")
    capture(tmp_path, 18, [article(URL, "Current report.")])

    output = trace(imported(tmp_path, capsys), "00000018-example/articles/0", capsys)

    assert "New text in this history · text" in output
    assert "Unordered observations" not in output and "Future report." not in output
    assert "First report." in output


def test_a_nested_capture_id_and_tied_versions_keep_their_exact_indices(tmp_path, capsys):
    articles = [article(f"{URL}/{i}", "Unrelated.") for i in range(11)]
    articles[2] = article(URL, "Closed.\x1b[2J")
    articles[10] = article(URL, "Open.")
    path = capture(tmp_path, 18, articles)
    manifest = json.loads(path.read_text())
    manifest["id"] = "wire/articles/2026"
    path.write_text(json.dumps(manifest))
    capture(tmp_path, 19, [article(URL, "Open.")])
    db = imported(tmp_path, capsys)

    output = trace(db, "00000019-example/articles/0", capsys)

    first = "wire/articles/2026/articles/2"
    second = "wire/articles/2026/articles/10"
    assert output.index(first) < output.index(second)
    assert "Unrelated." not in output and "\x1b" not in output
    assert "Closed.\\x1b[2J" in trace(db, first + "/text", capsys)


@pytest.mark.parametrize("reference", [
    "00000018-example/articles/00/text",
    "00000018-example/articles/0/body",
    "00000018-example/articles/9223372036854775808",
    "00000018-example/articles/" + "9" * 5000,
    "missing/articles/0",
])
def test_bad_references_stop_before_printing_a_history(tmp_path, capsys, reference):
    capture(tmp_path, 18, [article(URL, "Open.")])
    db = imported(tmp_path, capsys)
    with pytest.raises(SystemExit) as exc:
        main(["trace", reference, "--db", str(db)])
    failed = capsys.readouterr()
    assert exc.value.code == 2 and not failed.out and "news trace: error" in failed.err


def test_trace_reads_the_committed_wal_and_refuses_a_linked_archive(tmp_path, capsys):
    capture(tmp_path, 18, [article(URL, "Open.")])
    db = imported(tmp_path, capsys)
    reference = "00000019-example/articles/0"
    with closing(sqlite3.connect(db)) as reader:
        assert reader.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        # Pin the old snapshot to keep the new capture in the write-ahead log.
        reader.execute("BEGIN")
        reader.execute("SELECT id FROM captures").fetchall()
        capture(tmp_path, 19, [article(URL, "Closed.")])
        imported(tmp_path, capsys)
        assert "Closed." in trace(db, reference, capsys)
    link = tmp_path / "linked.db"
    link.symlink_to(db)
    with pytest.raises(SystemExit) as exc:
        main(["trace", reference, "--db", str(link)])
    assert exc.value.code == 2 and "linked SQLite file" in capsys.readouterr().err


def test_a_revision_cannot_rank_different_versions_at_the_same_instant(tmp_path, capsys):
    capture(tmp_path, 17, [article(URL, "Old.")])
    capture(tmp_path, 18, [article(URL, "North."), article(URL, "South.")])
    capture(tmp_path, 19, [article(URL, "Both.")] * 2)
    db = imported(tmp_path, capsys)
    warning = "Different versions at the same retrieval time · order unknown"
    for index in (0, 1):
        output = trace(db, f"00000018-example/articles/{index}", capsys)
        assert warning in output.split("Current source")[0]
    assert warning not in trace(db, "00000019-example/articles/0", capsys)


def test_a_buried_notice_is_quoted_with_its_own_wording_before_the_full_source(tmp_path, capsys):
    notice = "Correctie In de eerste versie stond 8,5 jaar. Het moet 8 jaar zijn."
    body = "Other material. " * 120 + notice
    capture(tmp_path, 18, [article(URL, body)])
    output = trace(imported(tmp_path, capsys), "00000018-example/articles/0", capsys)

    summary, source = output.split("Current source")
    assert notice in summary and "Other material." not in summary
    assert body in source


@pytest.mark.parametrize("field", ["title", "text"])
def test_each_notice_gets_its_own_bounded_preview_above_the_full_passage(tmp_path, capsys, field):
    first = "Correction. An earlier version " + "gave a wrong figure. " * 25 + "End of notice. "
    second = "Correctie: in een eerdere versie stond maandag in plaats van dinsdag."
    item = article(URL, "Road closed.")
    item[field] = first
    capture(tmp_path, 18, [item])
    item[field] += second
    capture(tmp_path, 19, [item])
    output = trace(imported(tmp_path, capsys), "00000019-example/articles/0", capsys)

    summary, source = output.split("Current source")
    previews = [line for line in summary.splitlines() if line.startswith("Possible editorial notice")]
    assert previews == [
        f"Possible editorial notice · {field} · {first[:400]}…",
        f"Possible editorial notice · {field} · {second}",
    ]
    assert first + second in source
