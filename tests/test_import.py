import json
import sqlite3
from contextlib import closing

import pytest

from news import store
from news.cli import main

from capture_examples import article, capture


def test_import_keeps_the_return_to_a_previous_version(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ".news" / "dogfood" / "captures"
    friday = article("https://example.org/bridge", "Opening Friday.")
    monday = dict(friday, text="Opening Monday.")
    capture(root, 18, [friday])
    capture(root, 19, [monday])
    capture(root, 20, [friday])

    main(["import"])

    assert capsys.readouterr().out == """\
Captures imported       3
Articles                1
Article versions        2
Observations            3
"""
    with closing(sqlite3.connect(tmp_path / ".news" / "stories.db")) as db:
        history = db.execute("""
            SELECT v.body, o.observed_at FROM observations o
            JOIN article_versions v ON v.id = o.version_id
            ORDER BY o.observed_at
        """).fetchall()
    assert history == [
        ("Opening Friday.", "2026-12-18T08:00:00+00:00"),
        ("Opening Monday.", "2026-12-19T08:00:00+00:00"),
        ("Opening Friday.", "2026-12-20T08:00:00+00:00"),
    ]


def test_importing_the_same_archive_twice_adds_nothing(tmp_path, capsys):
    db_path = tmp_path / "stories.db"
    capture(tmp_path, 20, [article("https://example.org/1", "Repairs started.")])
    args = ["import", "--captures", str(tmp_path), "--db", str(db_path)]
    main(args)
    capsys.readouterr()

    main(args)

    assert capsys.readouterr().out == """\
Captures imported       0
Articles                0
Article versions        0
Observations            0
"""
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1


def test_changed_capture_is_reported_without_replacing_saved_text(tmp_path, capsys):
    db_path = tmp_path / "stories.db"
    path = capture(tmp_path, 20, [article("https://example.org/1", "Repairs started.")])
    args = ["import", "--captures", str(tmp_path), "--db", str(db_path)]
    main(args)
    manifest = json.loads(path.read_text())
    manifest["articles"][0]["text"] = "Repairs finished."
    path.write_text(json.dumps(manifest))

    with pytest.raises(SystemExit) as exc:
        main(args)

    assert exc.value.code == 2
    assert path.parent.name in capsys.readouterr().err
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT body FROM article_versions").fetchall() == [("Repairs started.",)]


def test_retry_resumes_at_the_first_incomplete_capture(tmp_path, capsys):
    db_path = tmp_path / "stories.db"
    first = article("https://example.org/1", "Repairs started.")
    second = article("https://example.org/2", "The road closed.")
    capture(tmp_path, 18, [first])
    path = capture(tmp_path, 19, [second, dict(first, text="Repairs finished.")])
    capture(tmp_path, 20, [second])
    original = path.read_bytes()
    broken = json.loads(original)
    del broken["articles"][1]["published_at"]
    path.write_text(json.dumps(broken))
    args = ["import", "--captures", str(tmp_path), "--db", str(db_path)]

    with pytest.raises(SystemExit) as exc:
        main(args)

    assert exc.value.code == 2
    assert str(path) in capsys.readouterr().err
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT id FROM captures").fetchall() == [("00000018-example",)]
        assert db.execute("SELECT url FROM articles").fetchall() == [(first["url"],)]

    path.write_bytes(original)
    main(args)
    assert capsys.readouterr().out == """\
Captures imported       2
Articles                1
Article versions        2
Observations            3
"""


@pytest.mark.parametrize("destination", ["feed", "file link", "directory link"])
def test_import_protects_numbered_captures(tmp_path, capsys, destination):
    root = tmp_path / "captures"
    folder = capture(root, 20, []).parent
    feed = folder / "raw.xml"
    feed.touch()
    link = tmp_path / "link"
    link.symlink_to(feed)
    directory = tmp_path / "directory"
    directory.symlink_to(folder, target_is_directory=True)
    db_path = {
        "feed": feed,
        "file link": link,
        "directory link": directory / "new" / "stories.db",
    }[destination]

    with pytest.raises(SystemExit) as exc:
        main(["import", "--captures", str(root), "--db", str(db_path)])

    assert exc.value.code == 2
    assert "numbered captures" in capsys.readouterr().err
    assert feed.read_bytes() == b""
    assert not (folder / "new").exists()


def test_import_protects_a_linked_capture_before_it_has_a_manifest(tmp_path):
    root = tmp_path / "captures"
    capture(root, 20, [])
    folder = tmp_path / "unfinished"
    folder.mkdir()
    (root / "00000021-example").symlink_to(folder, target_is_directory=True)

    with pytest.raises(SystemExit) as exc:
        main(["import", "--captures", str(root), "--db", str(folder / "stories.db")])

    assert exc.value.code == 2
    assert not list(folder.iterdir())


def test_import_leaves_an_unrelated_database_untouched(tmp_path, capsys):
    db_path = tmp_path / "stories.db"
    with closing(sqlite3.connect(db_path)) as db:
        db.execute("CREATE TABLE stories (id INTEGER PRIMARY KEY)")
    original = db_path.read_bytes()
    capture(tmp_path, 20, [])

    with pytest.raises(SystemExit) as exc:
        main(["import", "--captures", str(tmp_path), "--db", str(db_path)])

    assert exc.value.code == 2
    assert "News2.0" in capsys.readouterr().err
    assert db_path.read_bytes() == original


def test_import_leaves_an_unrelated_hot_journal_for_its_owner(tmp_path, capsys):
    capture(tmp_path, 20, [])
    source = tmp_path / "writer.db"
    with closing(sqlite3.connect(source)) as db:
        db.execute("PRAGMA cache_size = 2")
        db.execute("CREATE TABLE stories (body BLOB)")
        db.execute("INSERT INTO stories VALUES (zeroblob(262144))")
        interrupted = source.read_bytes()
        rollback = (tmp_path / "writer.db-journal").read_bytes()

    db_path = tmp_path / "stories #1?.db"
    journal = tmp_path / "stories #1?.db-journal"
    db_path.write_bytes(interrupted)
    journal.write_bytes(rollback)

    with pytest.raises(SystemExit) as exc:
        main(["import", "--captures", str(tmp_path), "--db", str(db_path)])

    assert exc.value.code == 2
    assert "News2.0" in capsys.readouterr().err
    assert db_path.read_bytes() == interrupted
    assert journal.read_bytes() == rollback
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM stories").fetchone() == (0,)
    assert not journal.exists()


def test_initialization_excludes_competing_writers_through_schema_creation(tmp_path):
    path = tmp_path / "stories.db"
    attempts = []
    with closing(sqlite3.connect(path)) as db, closing(sqlite3.connect(path, timeout=0)) as rival:
        def compete(action, name, *_):
            if action == sqlite3.SQLITE_CREATE_TABLE or (
                action == sqlite3.SQLITE_PRAGMA and name == "application_id"
            ):
                try:
                    rival.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as error:
                    attempts.append(error.sqlite_errorcode)
                else:
                    attempts.append(sqlite3.SQLITE_OK)
                    rival.rollback()
            return sqlite3.SQLITE_OK

        db.set_authorizer(compete)
        store.initialize(db)
        assert attempts and set(attempts) == {sqlite3.SQLITE_BUSY}
        assert rival.execute("PRAGMA application_id").fetchone() == (store.APPLICATION_ID,)


@pytest.mark.parametrize("problem", ["empty ID", "missing ID", "missing timezone"])
def test_import_rejects_an_invalid_capture_before_recording_it(tmp_path, capsys, problem):
    db_path = tmp_path / "stories.db"
    path = capture(tmp_path, 20, [article("https://example.org/1", "Repairs started.")])
    data = json.loads(path.read_text())
    if problem == "missing timezone":
        data["articles"][0]["published_at"] = "2026-12-17T09:00:00"
    elif problem == "empty ID":
        data["id"] = ""
    else:
        data["articles"] = []
        del data["id"]
    path.write_text(json.dumps(data))

    with pytest.raises(SystemExit) as exc:
        main(["import", "--captures", str(tmp_path), "--db", str(db_path)])

    assert exc.value.code == 2
    assert str(path) in capsys.readouterr().err
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 0


def test_versions_belong_to_one_source_and_ignore_publication_time(tmp_path, capsys):
    db_path = tmp_path / "stories.db"
    item = article("https://example.org/1", "Repairs started.")
    capture(tmp_path, 20, [
        item,
        dict(item, published_at="2026-12-17T11:00:00+01:00"),
        dict(item, title="New headline"),
        dict(item, source="Radio"),
    ], feeds={"Daily": "ok", "Radio": "ok"})

    main(["import", "--captures", str(tmp_path), "--db", str(db_path)])

    assert capsys.readouterr().out == """\
Captures imported       1
Articles                2
Article versions        3
Observations            4
"""
    with closing(sqlite3.connect(db_path)) as db:
        rows = db.execute("""
            SELECT a.source, v.title, o.published_at FROM observations o
            JOIN article_versions v ON v.id = o.version_id
            JOIN articles a ON a.id = v.article_id
            ORDER BY o.article_index
        """).fetchall()
    assert rows == [
        ("Daily", "Bridge update", "2026-12-17T09:00:00+00:00"),
        ("Daily", "Bridge update", "2026-12-17T10:00:00+00:00"),
        ("Daily", "New headline", "2026-12-17T09:00:00+00:00"),
        ("Radio", "Bridge update", "2026-12-17T09:00:00+00:00"),
    ]


def test_import_preserves_incomplete_coverage_and_ambiguous_evidence(tmp_path):
    db_path = tmp_path / "stories.db"
    path = capture(
        tmp_path, 20, [article("https://example.org/1", "Repairs started.")],
        feeds={"Daily": "ok", "Radio": "error"}, invalid=1,
        extra_feeds=[{"name": "Daily", "status": "ok", "retrieved_at": "2026-12-20T08:01:00Z"}],
    )
    outage = capture(tmp_path, 21, [], feeds={"Daily": "error"})

    main(["import", "--captures", str(tmp_path), "--db", str(db_path)])

    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT name FROM sources ORDER BY name").fetchall() == [
            ("Daily",), ("Radio",),
        ]
        rows = db.execute("SELECT coverage_json FROM captures ORDER BY id").fetchall()
        assert [json.loads(row[0]) for row in rows] == [
            json.loads(p.read_text())["coverage"] for p in (path, outage)
        ]
        assert db.execute("""
            SELECT observed_at, body FROM observations o
            JOIN article_versions v ON v.id = o.version_id
        """).fetchall() == [(None, "Repairs started.")]
