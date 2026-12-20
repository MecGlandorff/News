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

The function takes passages that have already been split from the article.
Connecting it to saved feed captures is the next step.

## Running the tests

Use Python 3.12 and uv. On the first run, uv installs the dependencies pinned
in `uv.lock`. The tests use fictional examples and make no model calls.

```sh
uv run --locked pytest -q
```
