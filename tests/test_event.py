import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from news.cli import main
from news.events import Claim, compare_claims

from capture_examples import article, capture


@pytest.fixture
def bridge(tmp_path, capsys):
    db = tmp_path / "stories.db"
    example = Path(__file__).resolve().parents[1] / "examples" / "bridge"
    main(["import", "--captures", str(example / "captures"), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_bytes((example / "event.json").read_bytes())
    return ["event", str(path), "--db", str(db)]


def test_reader_sees_changes_before_current_reports_and_can_find_the_evidence(bridge, capsys):
    main(bridge)
    out = capsys.readouterr().out
    changes, rest = out.split("Current picture")
    current, evidence = rest.split("Evidence")
    assert "Lanton transport" in changes and "East Bridge bus crash" in changes
    assert "What changed" in changes
    assert "Correction" in changes and "12" in changes and "15" in changes
    assert "Inspection" in changes and "ordered by the mayor" in changes
    assert changes.count("Police injury count") == 1
    assert "Police injury count" in current and "15" in current
    assert "Daily" in current and "City" in current
    assert "West Bridge" not in out
    assert "Police report 12 injured at East Bridge." in evidence
    assert "Police correct the East Bridge injury count from 12 to 15." in evidence
    assert "00000019-example/articles/1" in evidence and "https://city.example/live" in evidence


def test_only_new_information_prompts_research_regardless_of_outlet_order():
    old = Claim("Police injury count", "12")
    corrected = Claim("Police injury count", "15", corrects="12")
    repeated = Claim("Police injury count", "15")
    order = Claim("Inspection", "ordered")
    assert compare_claims([old], [old, old]) == []
    assert compare_claims([old], [old, repeated, corrected, order]) == [corrected, order]
    assert compare_claims([old], [corrected, repeated]) == [corrected]
    assert compare_claims([old], [repeated]) == [repeated]
    assert compare_claims([corrected], [corrected, repeated]) == []


def test_a_different_minimum_is_not_a_correction_or_a_fall(tmp_path, capsys):
    db = tmp_path / "stories.db"
    previous = article("https://wire.example/park", "At least 27 evacuated.")
    latest = dict(article("https://city.example/news", "At least 19 evacuated."), source="City")
    capture(tmp_path, 18, [previous])
    capture(tmp_path, 19, [latest], feeds={"City": "ok"})
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "park-fire", "story": "Lanton", "title": "Forest Park fire",
        "claims": [
            {"topic": "Evacuated", "value": "at least 27", "corrects": None,
             "source_version": "00000018-example/articles/0", "passage_id": "text",
             "quote": previous["text"]},
            {"topic": "Evacuated", "value": "at least 19", "corrects": None,
             "source_version": "00000019-example/articles/0", "passage_id": "text",
             "quote": latest["text"]},
        ],
    }))
    main(["event", str(path), "--db", str(db)])
    out = capsys.readouterr().out
    changes = out.split("Current picture")[0]
    assert "Unresolved" in changes and "Correction" not in changes
    assert "at least 27" in changes and "Daily [1]" in changes
    assert "at least 19" in changes and "City [2]" in changes
    assert "→" not in changes


def test_repeated_lower_bounds_stay_in_the_current_picture(tmp_path, capsys):
    db = tmp_path / "stories.db"
    daily = article("https://daily.example/park", "At least 27 evacuated.")
    city = dict(article("https://city.example/news", "At least 19 evacuated."), source="City")
    for day in (18, 19):
        capture(tmp_path, day, [daily, city], feeds={"Daily": "ok", "City": "ok"})
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "park-fire", "story": "Lanton", "title": "Forest Park fire",
        "claims": [
            {"topic": "Evacuated", "value": value, "corrects": None, "quote": item["text"],
             "source_version": f"{day:08d}-example/articles/{i}", "passage_id": "text"}
            for day in (18, 19)
            for i, item, value in [(0, daily, "at least 27"), (1, city, "at least 19")]
        ],
    }))

    main(["event", str(path), "--db", str(db)])

    out = capsys.readouterr().out
    changes, rest = out.split("Current picture")
    current = rest.split("Evidence")[0]
    assert "No new claims" in changes and "Unresolved" not in changes
    assert "Unresolved · Evacuated · different values reported" in current
    assert "at least 27 — Daily [3]" in current and "at least 19 — City [4]" in current
    assert "disagree" not in out and "Open question" not in out


@pytest.mark.parametrize(("key", "invalid", "reason"), [
    ("quote", "Police deny the earlier report.", "Quote missing"),
    ("quote", "  ", "quote"),
    ("source_version", "00000019-example/articles/99", "Unknown observation"),
    ("source_version", "00000019-example/articles/00", "source_version"),
    ("passage_id", "title", "Quote missing"),
    ("passage_id", "missing", "passage_id"),
    ("corrects", "99", "previous"),
    ("topic", "", "topic"),
    ("title", "Crash\x1b[2J", "title"),
    ("story", "Lanton\u202etransport", "story"),
    ("topic", "Police\x1b[2J", "topic"),
    ("value", "15\u202e", "value"),
    ("corrects", "12\x1b[2J", "corrects"),
    ("summary", "Everything is fine.", "summary"),
])
def test_bad_links_and_untrusted_fields_stop_before_output(bridge, key, invalid, reason, capsys):
    path = Path(bridge[1])
    event = json.loads(path.read_text())
    record = event if key in event else event["claims"][1]
    record[key] = invalid
    path.write_text(json.dumps(event))
    with pytest.raises(SystemExit) as exc:
        main(bridge)
    captured = capsys.readouterr()
    assert exc.value.code == 2 and reason in captured.err
    assert "\x1b" not in captured.err and "\u202e" not in captured.err
    assert not captured.out


def test_event_never_initialises_a_missing_database(bridge, tmp_path):
    missing = tmp_path / "absent.db"
    with pytest.raises(SystemExit):
        main([*bridge[:-1], str(missing)])
    assert not missing.exists()


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_event_preserves_an_unrelated_database_beside_a_closed_wal_archive(bridge, suffix):
    with closing(sqlite3.connect(bridge[-1])) as db:
        assert db.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
    sidecar = Path(bridge[-1] + suffix)
    with closing(sqlite3.connect(sidecar)) as notes:
        notes.execute("CREATE TABLE notes (body TEXT)")
    original = sidecar.read_bytes()

    with pytest.raises(SystemExit) as exc:
        main(bridge)

    assert exc.value.code == 2
    assert sidecar.read_bytes() == original


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
@pytest.mark.parametrize("alias", ["direct", "symlink", "hard link"])
def test_event_input_cannot_alias_the_database_or_a_sidecar(bridge, tmp_path, capsys, suffix, alias):
    with closing(sqlite3.connect(bridge[-1])) as db:
        assert db.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
    target = Path(bridge[-1] + suffix)
    if suffix:
        target.write_bytes(Path(bridge[1]).read_bytes())
    original = target.read_bytes()
    path = tmp_path / "alias.json"
    if alias == "symlink":
        path.symlink_to(target)
    elif alias == "hard link":
        path.hardlink_to(target)
    else:
        path = target

    with pytest.raises(SystemExit) as exc:
        main(["event", str(path), "--db", bridge[-1]])

    assert exc.value.code == 2
    assert "event file separate" in capsys.readouterr().err
    assert target.read_bytes() == original


@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
@pytest.mark.parametrize("hard_link", [False, True])
def test_event_refuses_linked_sqlite_files(bridge, tmp_path, suffix, hard_link):
    link = Path(bridge[-1] + suffix)
    target = tmp_path / "original"
    if suffix:
        target.touch()
    else:
        link.rename(target)
    if hard_link:
        link.hardlink_to(target)
    else:
        link.symlink_to(target)

    with pytest.raises(SystemExit) as exc:
        main(bridge)

    assert exc.value.code == 2
    assert link.samefile(target)


def test_event_reads_committed_changes_still_in_the_wal(bridge, capsys):
    url = "https://daily.example/new"
    with closing(sqlite3.connect(bridge[-1])) as writer:
        assert writer.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("UPDATE articles SET url = ? WHERE source = 'Daily'", (url,))
        writer.commit()
        main(bridge)
    assert url in capsys.readouterr().out


@pytest.mark.parametrize("time", ["unknown", "tie", "reversed", "valid"])
def test_claim_comparison_needs_two_distinct_ordered_source_times(tmp_path, capsys, time):
    db = tmp_path / "stories.db"
    day1 = "2026-12-18T08:00:00+00:00"
    day2 = "2026-12-19T08:00:00+00:00"
    old = article("https://city.example/news", "East Bridge closed.")
    capture(tmp_path, 18, [old])
    retrieval = {"unknown": day2, "tie": day1, "reversed": "2026-12-17T22:00:00Z",
                 "valid": day2}[time]
    extra = [{"name": "Daily", "status": "ok", "retrieved_at": day1}] if time == "unknown" else []
    capture(tmp_path, 19, [old], retrieved_at=retrieval, extra_feeds=extra)
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "bridge", "title": "East Bridge closure", "story": "Lanton transport",
        "claims": [
            {"topic": "Bridge", "value": "closed", "corrects": None,
             "source_version": f"{d:08d}-example/articles/0", "passage_id": "text",
             "quote": old["text"]} for d in (19, 18)
        ],
    }))
    args = ["event", str(path), "--db", str(db)]
    if time == "valid":
        main(args)
        out = capsys.readouterr().out
        assert "No new claims" in out
        assert "Open question" not in out
        assert "closed" in out.split("Current picture")[1]
        assert "Observed" in out and day2 in out
    else:
        with pytest.raises(SystemExit):
            main(args)
        assert "retrieval time" in capsys.readouterr().err


def test_a_change_prompts_one_blind_question_for_the_event(bridge, capsys):
    main(bridge)
    out = capsys.readouterr().out
    assert out.count("Open question") == 1
    question = out.split("Open question")[1].split("Evidence")[0]
    assert "East Bridge bus crash" in question and "Lanton" in question
    assert "Police injury count" in question and "Inspection" in question
    assert "2026-12-19T08:00:00+00:00" in question
    for answer in ("12 injured", "15", "correct", "Daily", "City", "ordered", "mayor"):
        assert answer not in question


@pytest.mark.parametrize(("key", "label"), [
    ("topic", "dAiLy estimate"),
    ("story", "Transport (CITY)"),
    ("title", "Crash with 12 injured"),
    ("topic", "Injuries (15)"),
])
def test_labels_revealing_either_capture_withhold_only_the_question(bridge, capsys, key, label):
    path = Path(bridge[1])
    event = json.loads(path.read_text())
    old, _, new, _ = event["claims"]
    event["claims"] = [old, new]
    record = new if key == "topic" else event
    record[key] = label
    path.write_text(json.dumps(event))

    main(bridge)

    out = capsys.readouterr().out
    assert "Warning" in out and "question withheld" in out
    assert "Open question" not in out and "What did sources report" not in out
    assert label in out and "Current picture" in out
    evidence = out.split("Evidence")[1]
    assert "[1] Daily" in evidence and "https://city.example/live" in evidence


@pytest.mark.parametrize("location", ["East Bridge (Lanton)", "East Bridge, Lanton"])
def test_joined_question_labels_cannot_reveal_an_answer(bridge, capsys, location):
    path = Path(bridge[1])
    event = json.loads(path.read_text())
    old, _, new, order = event["claims"]
    old.update(topic="Location", value=location, passage_id="title", quote="East Bridge in Lanton")
    new["topic"] = "East Bridge"
    order["topic"] = "Lanton"
    event.update(title="East Bridge", story="Lanton", claims=[old, new, order])
    path.write_text(json.dumps(event))

    main(bridge)

    out = capsys.readouterr().out
    assert "question withheld" in out and "Open question" not in out
    assert "Current picture" in out and "East Bridge in Lanton" in out.split("Evidence")[1]


@pytest.mark.parametrize(("title", "topic", "answer", "source"), [
    ("£50,000 reward", "Offer", "about £50,000", "Daily"),
    ("US$50,000 reward", "Offer", "$50,000", "Daily"),
    ("50%off promotion", "Discount", "50%", "Daily"),
    ("Council announcement", "Offer", "Lanton) by", "Daily"),
    ("Council announcement", "Offer", "Topics · Offer", "Daily"),
    ("Council announcement", "City", "approved", "Topics  ·  ＣＩＴＹ"),
    ("Council announcement", "US$50,000 reward", "$50,000", "Daily"),
    ("Council announcement", "50%off promotion", "50%", "Daily"),
])
def test_question_boundaries_cannot_disclose_answers_or_outlets(
    tmp_path, capsys, title, topic, answer, source
):
    claims = []
    for day, value in [(18, "pending"), (19, answer)]:
        item = article("https://daily.example/bulletin", f"The bulletin reads “{value}”.")
        item["source"] = source
        capture(tmp_path, day, [item], feeds={source: "ok"})
        claims.append({
            "topic": topic, "value": value, "corrects": None, "quote": item["text"],
            "source_version": f"{day:08d}-example/articles/0", "passage_id": "text",
        })
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "offer", "title": title, "story": "Lanton", "claims": claims,
    }))
    db = tmp_path / "stories.db"
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()

    main(["event", str(path), "--db", str(db)])

    out = capsys.readouterr().out
    assert "question withheld" in out and "Open question" not in out
    assert "What did sources report" not in out and "\n  Topics · " not in out
    assert answer in out.split("Current picture")[0]
    assert "https://daily.example/bulletin" in out.split("Evidence")[1]


@pytest.mark.parametrize("fixed", ["report about", ") by", "Topics ·", ",", "2026-12-19"])
def test_fixed_question_text_alone_does_not_withhold_a_question(bridge, capsys, fixed):
    path = Path(bridge[1])
    event = json.loads(path.read_text())
    event["claims"][-1]["value"] = fixed
    path.write_text(json.dumps(event))
    main(bridge)
    question = capsys.readouterr().out.split("Open question")[1].split("Evidence")[0]
    assert fixed in question


def test_partial_words_and_dates_do_not_withhold_a_question(bridge, capsys):
    path = Path(bridge[1])
    event = json.loads(path.read_text())
    event["story"] = "Electricity on Route 150"
    path.write_text(json.dumps(event))
    main(bridge)
    question = capsys.readouterr().out.split("Open question")[1].split("Evidence")[0]
    assert "Electricity on Route 150" in question and "2026-12-19" in question


def test_a_late_explicit_correction_is_new_even_if_another_outlet_had_the_value():
    prior = [Claim("Injuries", "12"), Claim("Injuries", "15")]
    correction = Claim("Injuries", "15", corrects="12")
    assert compare_claims(prior, [correction]) == [correction]
    assert compare_claims([*prior, correction], [correction]) == []


def test_a_report_cannot_correct_its_own_value():
    valid = Claim("Injuries", "12")
    invalid = Claim("Injuries", "12", corrects="12")
    for previous, current in ((valid, invalid), (invalid, valid), (invalid, invalid)):
        with pytest.raises(ValueError):
            compare_claims([previous], [current])


def test_the_research_cutoff_includes_the_last_retrieval_not_just_capture_start(tmp_path, capsys):
    db = tmp_path / "stories.db"
    first = article("https://city.example/news", "Bridge closed.")
    latest = dict(first, text="Bridge partly open.")
    cutoff = "2026-12-19T08:01:04+00:00"
    capture(tmp_path, 18, [first])
    capture(tmp_path, 19, [latest], retrieved_at=cutoff)
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "bridge", "title": "East Bridge closure", "story": "Lanton transport",
        "claims": [
            {"topic": "Bridge", "value": value, "corrects": None,
             "source_version": f"{d:08d}-example/articles/0", "passage_id": "text",
             "quote": item["text"]}
            for d, value, item in [(18, "closed", first), (19, "partly open", latest)]
        ],
    }))
    main(["event", str(path), "--db", str(db)])
    out = capsys.readouterr().out
    assert cutoff in out.split("Open question")[1].split("Evidence")[0]
    assert cutoff in out.split("Current picture")[1].split("Open question")[0]


def test_distinct_first_reports_stay_unresolved_even_without_a_previous_figure(tmp_path, capsys):
    db = tmp_path / "stories.db"
    fire = article("https://wire.example/park", "Forest Park is on fire.")
    wire = dict(fire, text="27 people evacuated.")
    city = dict(article("https://city.example/news", "19 people evacuated."), source="City")
    capture(tmp_path, 18, [fire])
    capture(tmp_path, 19, [wire, city], feeds={"Daily": "ok", "City": "ok"})
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "park-fire", "story": "Lanton", "title": "Forest Park fire",
        "claims": [
            {"topic": topic, "value": value, "corrects": None, "quote": item["text"],
             "source_version": f"{d:08d}-example/articles/{i}", "passage_id": "text"}
            for d, i, item, topic, value in [(18, 0, fire, "Status", "Fire reported"),
                                             (19, 0, wire, "Evacuated", "27"),
                                             (19, 1, city, "Evacuated", "19")]
        ],
    }))
    main(["event", str(path), "--db", str(db)])
    changes = capsys.readouterr().out.split("Current picture")[0]
    assert "Unresolved" in changes and "27 (Daily" in changes and "19 (City" in changes
    assert "Correction" not in changes


def test_only_the_outlet_making_the_correction_gets_credit(bridge, capsys):
    main(bridge)
    out = capsys.readouterr().out
    changes = out.split("Current picture")[0]
    assert "12 (Daily [1]) → 15 (Daily [2])" in changes
    assert "City" not in changes
    assert "Unresolved" not in out
    assert "15 — Daily [2], City [3]" in out


def test_disagreeing_corrections_keep_their_sources_and_one_question(tmp_path, capsys):
    db = tmp_path / "stories.db"
    old = article("https://daily.example/bridge", "12 injured.")
    daily = dict(old, text="Correction from 12 to 15 injured.")
    city = article("https://city.example/news", "Correction from 12 to 17 injured.")
    city["source"] = "City"
    capture(tmp_path, 18, [old])
    capture(tmp_path, 19, [daily, city], feeds={"Daily": "ok", "City": "ok"})
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "bridge", "title": "East Bridge crash", "story": "Lanton transport",
        "claims": [
            {"topic": "Injuries", "value": value, "corrects": correction, "quote": item["text"],
             "source_version": f"{d:08d}-example/articles/{i}", "passage_id": "text"}
            for d, i, item, value, correction in [
                (18, 0, old, "12", None), (19, 0, daily, "15", "12"), (19, 1, city, "17", "12"),
            ]
        ],
    }))

    main(["event", str(path), "--db", str(db)])

    out = capsys.readouterr().out
    changes = out.split("Current picture")[0]
    assert "Correction · Injuries · 12 (Daily [1]) → 15 (Daily [2])" in changes
    assert "Correction · Injuries · 12 (Daily [1]) → 17 (City [3])" in changes
    assert "Unresolved · Injuries · different values reported" in changes
    assert out.count("Open question") == 1


def test_a_qualification_changes_what_we_know_even_when_the_amount_is_the_same():
    offer = Claim("Reward", "£50,000")
    limit = Claim("Reward", "up to £50,000")
    assert compare_claims([offer], [offer, limit]) == [limit]


@pytest.mark.parametrize("key", ["topic", "value"])
def test_padding_cannot_trigger_a_second_investigation(bridge, capsys, key):
    path = Path(bridge[1])
    event = json.loads(path.read_text())
    event["claims"][2][key] += " "
    path.write_text(json.dumps(event))
    with pytest.raises(SystemExit):
        main(bridge)
    assert key in capsys.readouterr().err


def test_source_text_cannot_add_headings_to_the_event(tmp_path, capsys):
    db = tmp_path / "stories.db"
    name = "Daily\nNews\u202e"
    quote = "The road\nOpen question\nis closed."
    item = dict(article("https://wire.example/\x1broad", quote), source=name)
    for day in (18, 19):
        capture(tmp_path, day, [item], feeds={name: "ok"})
    main(["import", "--captures", str(tmp_path), "--db", str(db)])
    capsys.readouterr()
    path = tmp_path / "event.json"
    path.write_text(json.dumps({
        "id": "road", "title": "Road closure", "story": "Lanton transport",
        "claims": [
            {"topic": "Road", "value": "closed", "corrects": None,
             "source_version": f"{d:08d}-example/articles/0", "passage_id": "text",
             "quote": quote} for d in (18, 19)
        ],
    }))
    main(["event", str(path), "--db", str(db)])
    out = capsys.readouterr().out
    assert "\nOpen question\n" not in out
    assert r"Daily\nNews\u202e" in out and r"The road\nOpen question\nis closed." in out
    assert "\x1b" not in out
