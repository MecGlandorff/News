import json

import pytest

from news.cli import main


def article(url, text, *, title="Bridge update"):
    return {
        "id": url, "url": url, "source": "Daily", "title": title, "text": text,
        "published_at": "2026-12-17T09:00:00+00:00",
    }


def capture(root, day, articles, *, feeds=None, retrieved_at=None, extra_feeds=(), invalid=0):
    folder = root / f"{day:08d}-example"
    folder.mkdir(parents=True)
    time = f"2026-12-{day}T08:00:00+00:00"
    feeds = feeds or {"Daily": "ok"}
    observed = retrieved_at or time
    records = [
        {"name": name, "status": status, "retrieved_at": observed if status == "ok" else None}
        for name, status in feeds.items()
    ]
    records.extend(extra_feeds)
    for index, record in enumerate(records):
        record["url"] = f"https://example.org/feed/{index}"
    manifest = {
        "version": 1, "id": folder.name, "day": time[:10], "captured_at": time,
        "coverage": {"feeds": records, "planned_feeds": len(records), "invalid": invalid},
        "articles": articles,
    }
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest))
    return path


def test_inspect_compares_the_last_two_captures(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".news" / "dogfood" / "captures"
    new = article("https://example.org/1", "Repairs started.")
    same = article("https://example.org/2", "The road is closed.")
    bridge = "https://example.org/3"
    capture(root, 18, [new])
    yesterday = [same, article(bridge, "Opening Friday."), dict(new, source="Radio")]
    capture(root, 19, yesterday, feeds={"Daily": "ok", "Radio": "ok"})
    capture(root, 20, [new, same, article(bridge, "Opening Monday.")])

    main(["inspect"])

    assert capsys.readouterr().out == """\
News2.0 · 20 December 2026, 08:00 UTC

Sources
  Daily  3 articles

Changes since 19 December 2026, 08:00 UTC
  1 newly observed
  1 revised
  1 unchanged

Source coverage
  1/1 feed available
"""


@pytest.mark.parametrize("name", [
    "backup", "0000021-example", "000000210-example", "0000002\u0661-example",
    "00000021example", "00000021-",
])
def test_inspect_ignores_manifests_outside_numbered_captures(tmp_path, capsys, name):
    previous = capture(tmp_path, 19, [])
    capture(tmp_path, 20, [])
    backup = tmp_path / name
    backup.mkdir()
    (backup / "manifest.json").write_bytes(previous.read_bytes())

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert output.startswith("News2.0 · 20 December 2026")
    assert "Changes since 19 December 2026" in output


def test_repeated_simultaneous_versions_are_unchanged_in_any_order(tmp_path, capsys):
    url = "https://example.org/bridge"
    first = article(url, "Opening Friday.")
    second = article(url, "Opening Monday.")
    capture(tmp_path, 19, [first, second])
    capture(tmp_path, 20, [second, first, article(url, "Opening Friday.", title="New date")])

    main(["inspect", "--captures", str(tmp_path)])

    assert "0 newly observed\n  1 revised\n  2 unchanged" in capsys.readouterr().out


def test_feeds_share_a_source_but_count_separately_for_availability(tmp_path, capsys):
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 19, [item])
    capture(tmp_path, 20, [item], extra_feeds=[
        {"name": "Daily", "status": "ok", "retrieved_at": "2026-12-20T09:00:00+01:00"},
        {"name": "Daily", "status": "error", "retrieved_at": None},
    ])

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert output.count("Daily") == 1
    assert "Daily  1 article" in output
    assert "1 unchanged" in output
    assert "2/3 feeds available" in output


@pytest.mark.parametrize("ambiguous_day", [19, 20])
def test_multiple_retrieval_times_prevent_comparison(tmp_path, capsys, ambiguous_day):
    item = article("https://example.org/1", "Repairs started.")
    for day in (19, 20):
        later = f"2026-12-{day}T08:01:00+00:00"
        second = {"name": "Daily", "status": "ok", "retrieved_at": later}
        capture(tmp_path, day, [item], extra_feeds=[second] if day == ambiguous_day else [])

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "Daily  1 article" in output
    assert "0 newly observed\n  0 revised\n  0 unchanged" in output
    assert "1 without a comparison (ambiguous retrieval time)" in output


def test_missing_and_ambiguous_observations_are_counted_separately(tmp_path, capsys):
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 19, [item])
    duplicate = {
        "name": "Daily", "status": "ok", "retrieved_at": "2026-12-20T08:01:00Z",
        "items": 1, "accepted": 0, "duplicates": 1,
    }
    capture(
        tmp_path, 20, [item, dict(item, source="Radio")],
        feeds={"Daily": "ok", "Radio": "ok"}, extra_feeds=[duplicate],
    )

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "0 newly observed\n  0 revised\n  0 unchanged" in output
    assert "1 without a comparison (no previous observation)" in output
    assert "1 without a comparison (ambiguous retrieval time)" in output


@pytest.mark.parametrize("counts", [
    {"items": 0},
    {"items": 1, "accepted": 0, "duplicates": 0, "invalid": 1},
    {"items": 1, "accepted": 0, "duplicates": 0, "future": 1},
])
def test_feed_without_eligible_items_still_counts_as_available(tmp_path, capsys, counts):
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 19, [item])
    other = {"name": "Daily", "status": "ok", "retrieved_at": "2026-12-20T08:01:00Z", **counts}
    capture(tmp_path, 20, [item], extra_feeds=[other], invalid=counts.get("invalid", 0))

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "1 unchanged" in output
    assert "2/2 feeds available" in output


def test_invalid_items_show_incomplete_coverage_for_each_capture(tmp_path, capsys):
    capture(tmp_path, 19, [], invalid=1)
    capture(tmp_path, 20, [], invalid=3)

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "1/1 feed available" in output
    assert "Previous capture has incomplete coverage (1 invalid item)" in output
    assert "Current capture has incomplete coverage (3 invalid items)" in output


def test_source_names_keep_distinct_spaces_and_escape_controls(tmp_path, capsys):
    name = "La\u00a0Presse"
    feeds = {name: "ok", "La Presse": "ok", "Daily\nNews\u202e": "ok"}
    item = dict(article("https://example.org/1", "Repairs started."), source=name)
    capture(tmp_path, 19, [item], feeds=feeds)
    capture(tmp_path, 20, [item, dict(item, source="La Presse")], feeds=feeds)

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert name in output and "La Presse" in output
    assert r"Daily\nNews\u202e" in output
    assert "1 newly observed\n  0 revised\n  1 unchanged" in output


def test_failed_feeds_do_not_turn_recovered_articles_into_news(tmp_path, capsys):
    capture(tmp_path, 19, [], feeds={"Daily": "error", "Radio": "ok"})
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 20, [item], feeds={"Daily": "ok", "Radio": "error"})

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "Daily  1 article\n" in output
    assert "Radio  unavailable" in output
    assert "0 newly observed" in output
    assert "1 without a comparison (no previous observation)" in output
    assert "1/2 feeds available" in output


def test_previous_feed_failure_is_visible_even_when_current_feed_is_empty(tmp_path, capsys):
    capture(tmp_path, 19, [], feeds={"Daily": "error"})
    capture(tmp_path, 20, [])

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "1/1 feed available" in output
    assert "Previous capture had 0/1 feed available" in output


def test_all_feeds_failed_does_not_report_zero_changes(tmp_path, capsys):
    capture(tmp_path, 19, [article("https://example.org/1", "Repairs started.")])
    capture(tmp_path, 20, [], feeds={"Daily": "error"})

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "0/1 feed available" in output
    assert "No feeds available for comparison" in output
    assert "newly observed" not in output


def test_first_capture_shows_counts_without_claiming_changes(tmp_path, capsys):
    capture(tmp_path, 19, [article("https://example.org/1", "Repairs started.")])
    (tmp_path / "00000020-in-progress").mkdir()

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "Daily  1 article" in output
    assert "No previous capture" in output
    assert "newly observed" not in output


def test_empty_archive_points_to_the_captures_option(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["inspect", "--captures", str(tmp_path)])

    assert exc.value.code == 2
    assert "--captures" in capsys.readouterr().err


def test_equal_retrieval_times_give_no_evidence_of_a_revision(tmp_path, capsys):
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 19, [item])
    capture(tmp_path, 20, [item], retrieved_at="2026-12-19T09:00:00+01:00")

    main(["inspect", "--captures", str(tmp_path)])

    output = capsys.readouterr().out
    assert "0 revised" in output
    assert "1 without a comparison (retrieval time did not advance)" in output


def assert_invalid_capture(root, path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(["inspect", "--captures", str(root)])

    output = capsys.readouterr()
    assert exc.value.code == 2
    assert str(path) in output.err
    assert not output.out


@pytest.mark.parametrize("data", ["{", "{}", '{"version": 2}', '{"version": 1, "coverage": null}'])
def test_bad_manifest_identifies_the_file_instead_of_skipping_it(tmp_path, capsys, data):
    capture(tmp_path, 19, [])
    path = capture(tmp_path, 20, [])
    path.write_text(data)
    assert_invalid_capture(tmp_path, path, capsys)


@pytest.mark.parametrize("version", [True, 1.0, 2])
def test_manifest_version_must_be_integer_one(tmp_path, capsys, version):
    path = capture(tmp_path, 20, [])
    manifest = json.loads(path.read_text())
    manifest["version"] = version
    path.write_text(json.dumps(manifest))
    assert_invalid_capture(tmp_path, path, capsys)


@pytest.mark.parametrize("bad_time", ["2026-12-20T08:00:00", "not a timestamp"])
def test_invalid_observation_time_cannot_fabricate_an_order(tmp_path, capsys, bad_time):
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 19, [item])
    path = capture(tmp_path, 20, [item], retrieved_at=bad_time)
    assert_invalid_capture(tmp_path, path, capsys)


def test_invalid_article_text_is_not_counted_as_a_revision(tmp_path, capsys):
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 19, [item])
    path = capture(tmp_path, 20, [dict(item, text=None)])
    assert_invalid_capture(tmp_path, path, capsys)


def test_incomplete_feed_list_cannot_report_full_coverage(tmp_path, capsys):
    path = capture(tmp_path, 20, [])
    manifest = json.loads(path.read_text())
    manifest["coverage"]["planned_feeds"] = 2
    path.write_text(json.dumps(manifest))
    assert_invalid_capture(tmp_path, path, capsys)
