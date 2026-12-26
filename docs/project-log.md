# Project log

## 2026-12-26

[`news trace`](../README.md#tracing-one-observation) follows an evidence
reference from `news event` back to the saved headline and text. A
restored headline now points to its earlier appearance. The
[trace tests](../tests/test_trace.py) cover simultaneous versions,
overlapping captures and gaps in retrieval times. These checks help a
reader separate a wording change from a new fact.

## 2026-12-25

[`news event`](../README.md#following-one-event) compares manually linked
claims in two imported captures. It shows changes before the latest
reports, cites the saved passages and asks one question about new material.
The [bridge example](../examples/bridge/event.json) and
[event tests](../tests/test_event.py) distinguish a correction, a repeated
count and a separate inspection order. The command leaves the question
open for further research.

## 2026-12-23

[`news import`](../README.md#importing-saved-news) stores each observation
in SQLite so we can trace an article back through the archive even when
a source restores an earlier headline. The [import tests](../tests/test_import.py)
cover repeated imports, interrupted writes and gaps in feed coverage.
The next step is to show the history of one article with a link back to
each saved observation.

## 2026-12-20

[`news inspect`](../README.md#inspecting-saved-news) connects the passage
comparison to saved collector manifests. It shows when missing feed data
prevents a comparison, so a returning source does not produce a misleading
spike in new articles. The next step is to store observations in SQLite
so we can inspect changes across more than two captures.

The [passage comparison](../src/news/sources.py) preserves earlier evidence
when a later edit changes only the headline. A local replay of 21 saved
captures from December 5–11 counted how many of the 155 articles with
multiple versions had body text in the editor input at least once.

| When passages were selected | Local prototype | New comparison |
| --- | ---: | ---: |
| After importing the whole week | 113 | 155 |
| After each capture | 148 | 155 |

The replay used the local prototype at `ba2941c` to prepare editor inputs
from captures 128–148. It measured text availability without calling a
model. The [offline tests](../tests/test_sources.py) use fictional examples.
