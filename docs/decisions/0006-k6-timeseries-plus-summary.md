# ADR-0006: k6 output = time-series CSV + summary JSON

- Status: Accepted
- Date: 2026-07-01

## Context

The core question is: *at which VU level does the service cross its thresholds?*
Answering it requires latency and error rate as a **function of time** (and thus
of VU count), not just an end-of-run aggregate. A single aggregated summary
cannot locate the breakpoint stage.

## Decision

k6 emits two artifacts:

- **`k6 run --out csv=reports/<id>_k6.csv`** — a per-sample time series including
  `http_req_duration`, `http_req_failed`, and the `vus` gauge, each timestamped
  and tagged with `testid`.
- **`handleSummary` → `reports/<id>_k6_summary.json`** — the thresholds (defined
  once, in `scenarios/ramp.js`) and their pass/fail verdict.

`merge.py` buckets the k6 CSV and the stats CSV into time windows, reads VU per
window from the `vus` gauge, computes p95 latency and error rate per window,
joins the resource columns, and reports the first window that breaks a threshold
plus the resource state at that point.

## Consequences

- The breakpoint stage becomes locatable — the whole point of the tool.
- Thresholds stay defined in exactly one place (`ramp.js`); the report reads them
  from the summary, with no duplication into the config file.
- The CSV can be large. `merge.py` stream-parses and aggregates into buckets,
  never holding the whole file in memory. `reports/` is gitignored.
- Both the k6 CSV and the stats CSV are parsed with the same stdlib `csv` module
  (see [0007](0007-merge-stdlib-only.md)).

## Alternatives rejected

- **`--summary-export` / `handleSummary` only:** an end-of-run aggregate; cannot
  locate the breakpoint. Insufficient — this was the original spec's gap.
- **`--out json`:** same time series but larger files and json-lines parsing; no
  benefit over CSV here.
- **xk6-dashboard / Prometheus output:** an extra dependency for live viewing;
  out of v1 scope (see [0009](0009-v1-scope-single-resource-source.md)).
