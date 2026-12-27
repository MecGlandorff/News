# News2.0

News2.0 tracks how news stories develop over time. The goal is to trace each
update to what a source reported at the time, even if the article later changes.

## Inspecting saved news

With Python 3.12 and uv, this command compares the two latest saved
captures in `.news/dogfood/captures`.

```sh
uv run news inspect
```

If the collector runs elsewhere, point the command at its captures directory.

```sh
uv run news inspect --captures /path/to/captures
```

The command reads `manifest.json` in the collector's numbered directories.
It skips folders that have no manifest yet. It shows times in UTC, article
counts per source and how many feeds were available. With a single capture
you get the counts without a comparison.

The comparison counts entries in the latest capture. Each entry is matched
by source and URL against the previous capture.

- **Newly observed** means the URL was absent from that source in the
  previous capture. The article may have appeared earlier.
- **Revised** means the headline or RSS body changed. Even a spelling
  correction counts. The command makes no judgment about news value.
- **Unchanged** means one version in the previous capture had both the
  same headline and the same RSS body.

Feeds count separately toward availability. A source is marked unavailable
only if all its feeds fail. The report shows any previous feed outages
and flags incomplete coverage for each capture with invalid items.

The report counts entries **without a comparison** separately for each
reason. A source may have had no successful feed in the previous capture,
its retrieval time may be ambiguous, or the time may not have advanced
between captures.

An empty feed or one with only invalid or future-dated items still counts
as available. Its retrieval time does not affect articles from another
feed. A feed that returned duplicates can still have observed the article.

The command reads local files only and leaves the collector archive intact.

## Importing saved news

To keep a local history across all saved captures, run the import from the
project directory.

```sh
uv run news import
```

The command reads the same archive as `news inspect` and creates
`.news/stories.db`. Use `--captures` to choose another archive or `--db`
to choose another SQLite file. The import runs offline and leaves the
archive intact.

The exact source name and URL identify an article. Each distinct
combination of headline and RSS body is a version. If a headline changes
from Friday to Monday and back to Friday while the body stays the same,
the database holds two versions and three observations. Each observation
points back to its capture ID and position in the article list.

The import keeps publication time separate from feed retrieval time. If
several feeds could have supplied the article at different times, the
retrieval time stays unknown. The capture retains the original feed
coverage, even when every feed failed.

The counts show what this run added. Each capture is saved in one
transaction, so you can rerun the command after an interruption. If a
known capture ID has different contents, the import stops and reports
the file. Earlier captures stay intact.

## Following one event

Use two saved captures to see what the selected sources reported, what
changed and which passages support each claim. Try the fictional example
in a separate database.

```sh
uv run --locked news import --captures examples/bridge/captures --db .news/bridge.db
uv run --locked news event examples/bridge/event.json --db .news/bridge.db
```

The police correct the injury count from 12 to 15. Daily reports the
correction and City repeats the new figure. Only Daily reports an
inspection order. The order and the correction appear separately.
The bulletin about West Bridge stays out of the East Bridge event.

### What the editor supplies

Start with the [example event file](examples/bridge/event.json). Give the
incident an ID, a neutral title and the name of its broader story. Check
the place, actors, time and action before linking a passage. Two incidents
in the same city can share a story while keeping separate events.

For each claim, provide a topic and a value. Include the speaker in the
topic when attribution matters. Keep units, qualifiers and time references
in the value. Use the same wording for equivalent reports across languages.
Set `corrects` to the earlier value only when the quoted source explicitly
corrects it. Otherwise use `null`. A claim cannot correct its own value
in either capture. Use printable characters in the event labels and
values.

Identify the capture and zero-based article index with
`<capture-id>/articles/<index>`. Choose `title` or `text` and copy an exact
quote, including any line breaks. News2.0 checks the passage against the
imported version and gets the outlet, URL and retrieval time from SQLite.
The editor remains responsible for whether the passage actually supports
the claim and belongs to the event.

### When a question opens

The command compares two captures with known, ordered retrieval times.
It groups identical topic and value pairs and credits each correction
to the outlets that reported it. When current reports give different
values for one topic, the difference remains unresolved even if both
outlets issued corrections. The figures can be compatible. For example,
“at least 19” and “at least 27” can both be true. A lower minimum alone
cannot establish a decrease. Repeated differences appear in the current
picture, which covers only the selected reports in the newer capture.

A new topic, a different value or a newly reported correction prompts
one question for the event. Repeats alone prompt none. The question
uses the title, story, changed topics and latest retrieval time. Running
the same comparison again reproduces the same output.

The command checks each label and both lines of the question for outlet
names and claim values from either capture. A match can span a label and
the surrounding wording. For example, the title “£50,000 reward” would
reveal the answer “about £50,000” after “What did sources report about”.
The command warns you and withholds the question while still showing the
comparison and evidence.

The check ignores case and treats runs of whitespace as a single space.
It matches “$50,000” in “US$50,000” but skips “15” inside “150”. Matches
confined to the fixed wording or timestamp do not count. Review the
labels yourself for paraphrases and other clues that could give away
the answer.

The command reads an existing SQLite archive offline, including committed
changes in its write-ahead log. Keep the event file separate from the
database and its sidecars. The command refuses linked database or sidecar
files and stops if a sidecar contains another SQLite database.

The command does not launch researchers, store their answers or infer
event membership. Before connecting a live researcher, check that a
restart cannot repeat a search and that two researchers citing the same
dispatch preserve its common origin.

## Tracing one observation

Copy a reference from `news event` to compare the saved article with
earlier wording. `news trace` requires `--db` to identify the archive
you used for the event. After importing the bridge example, run

```sh
uv run --locked news trace 00000019-example/articles/0/text --db .news/bridge.db
```

Daily's headline stayed the same. The saved text changed from an injury
count of 12 to a correction giving 15. You can also use `/title` or leave
off the field. All three forms show both fields so you can check the
quote in context.

The command reads the local database offline. It follows the exact source
name and URL back to the most recent earlier retrieval. If a whole version
or just one field returns, you can follow the printed reference to its
last match. Simultaneous versions appear together. Their order is unknown.

Later captures and later retrievals are excluded. If an observation has
an ambiguous retrieval time, the command flags the gap and withholds the
list of new fields. It stops if the selected observation itself has no
known retrieval time.

“New text” means the wording has not appeared before in this article's
ordered history. Even a spelling edit can qualify. A few English and
Dutch phrases flag possible editorial notices for review. The command
quotes up to 400 characters from the start of each notice and keeps the
full saved passage below. A notice can already be present in the first
copy. Check the saved wording before drawing conclusions about a claim.

## Editorial proposals and reviews

News2.0 defines two [JSON schemas](src/news/schemas.py).

- `edit-v1` describes the changes an editor proposes and how the editor handled
  each source passage.
- `review-v1` records three judgments. Does the source support the claim? Does
  the claim belong to this story? Does it add new information?

Suppose a city expects a bridge to open on Friday. A proposal that says the
opening is confirmed can still pass schema validation. A reviewer must check
whether the source supports that level of certainty.

## Comparing article versions

[changed_passages](src/news/sources.py) selects passages for review. Each
observation records which version of an article we saw, when we saw it
and which passages it contained.

If a newspaper changes only the headline of the bridge article, the first
observation still shows the original headline and body. The second shows
just the new headline. If the opening date changes from Friday to Monday
and back to Friday, both changes appear.

The comparison uses the most recent prior observation of the same article.
Use UTC observation times and a document ID specific to the source and
article. Simultaneous versions never hide each other's text. On the next
observation, a passage counts as unchanged only if every version at the
previous time had the same text in the same field.

The inspection command treats the headline and RSS body as separate
passages. It keeps both in memory for the comparison.

## Running the tests

On the first run, uv installs the dependencies pinned in `uv.lock`.
The tests use fictional examples and make no model calls.

```sh
uv run --locked pytest -q
```
