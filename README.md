# News2.0

News2.0 tracks how news stories develop over time. The goal is to trace each
update to what a source reported at the time, even if the article later changes.

## Editorial proposals and reviews

This first step defines two [JSON schemas](src/news/schemas.py).

- `edit-v1` describes the changes an editor proposes and how the editor handled
  each source passage.
- `review-v1` records three judgments. Does the source support the claim? Does
  the claim belong to this story? Does it add new information?

Suppose a city expects a bridge to open on Friday. A proposal that says the
opening is confirmed can still pass schema validation. A reviewer must check
whether the source supports that level of certainty.

## Running the tests

Use Python 3.12 and uv. On the first run, uv installs the dependencies pinned
in `uv.lock`. The tests use fictional examples and make no model calls.

```sh
uv run --locked pytest -q
```
