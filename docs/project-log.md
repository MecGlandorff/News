# Project log

## 2026-12-20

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
