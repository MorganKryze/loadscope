# ADR-0007: `merge.py` is pure Python stdlib, no third-party deps

- Status: Accepted
- Date: 2026-07-01

## Context

`merge.py` joins two CSV files and one small JSON file, then emits Markdown. It
could be written with pandas.

## Decision

`merge.py` uses only the Python 3 standard library (`csv`, `json`). No `pip
install`.

## Consequences

- Honors the tool's "no install" promise: the only PC prerequisite for merging is
  Python 3 itself.
- The nearest-bucket temporal join over a few hundred rows is trivial in stdlib.
- Bucket size defaults to the stats poll interval (or a small multiple) to absorb
  the sampling jitter between the two streams.

## Alternatives rejected

- **pandas:** a heavier dependency requiring `pip`, with no real benefit at this
  data size.
