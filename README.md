# loadscope

[![CI](https://github.com/MorganKryze/loadscope/actions/workflows/ci.yml/badge.svg)](https://github.com/MorganKryze/loadscope/actions/workflows/ci.yml)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)

Measure how many concurrent users a Dockerized service on a VPS sustains before
it crosses your quality thresholds, and track its CPU/RAM during the ramp — from
the correlated report you get at the end of every run.

Load is generated from your PC (not the VPS, so it doesn't bias the measurement).
See [`docs/SPEC.md`](docs/SPEC.md) and [`docs/decisions/`](docs/decisions/) for the design.

## Prerequisites

**PC:**

- [just](https://github.com/casey/just) (`brew install just` on macOS)
- [k6](https://grafana.com/docs/k6/latest/set-up/install-k6/) (`brew install k6` on macOS)
- Python 3 (for the report merge — stdlib only, nothing to `pip install`)
- An SSH client, with **key-based** access to the VPS (no password prompt —
  loadscope uses `BatchMode`)

**VPS:**

- Docker installed and running
- Your service running in a container
- SSH access

**Both hosts:** clocks NTP-synced (loadscope's preflight verifies this).

## Setup

```bash
git clone https://github.com/MorganKryze/loadscope.git && cd loadscope
just setup
```

Optional: install `bash-toolbox` locally for nicer interactive logs:

```bash
just toolbox
```

`just setup` asks first for the mandatory values (`SSH_TARGET`,
`SERVICE_CONTAINER`, `TARGET_URL`), then asks whether to keep the optional values
at their defaults. It writes `config/target.env` and verifies that the generated
config loads.

## Usage

Run from the clone (default, zero install):

```bash
just preflight   # dry-check the environment
just run         # full run -> reports/<testid>_report.md
```

Regenerate a report from an existing run's artifacts:

```bash
just report ls-20260701-120000
```

## Just Recipes

Run `just` (or `just --list`) for the full recipe list with descriptions; the
`justfile` is the source of truth. The main ones: `setup`, `preflight`, `run`,
`report <testid>`, `test`.

Optional — put it on your PATH:

```bash
ln -s "$(pwd)/loadscope" ~/.local/bin/loadscope   # ~/.local/bin must be on PATH
loadscope run                                     # now works from anywhere
```

## Configuration

All settings live in `config/target.env` (gitignored). CLI flags override it:

| Variable            | Meaning                                               |
| ------------------- | ----------------------------------------------------- |
| `SSH_TARGET`        | `user@host` or a `~/.ssh/config` alias                |
| `SERVICE_CONTAINER` | container name/id to watch with `docker stats`        |
| `TARGET_URL`        | HTTP URL of the service to load (as seen from the PC) |
| `TESTID_PREFIX`     | prefix for generated testids (default `ls`)           |
| `MAX_VUS`           | ramp ceiling                                          |
| `STAGE_DURATION`    | per-stage duration                                    |
| `CLOCK_SKEW_MAX_S`  | tolerated PC↔VPS clock skew                           |
| `POLL_INTERVAL_S`   | `docker stats` sampling interval, seconds (the report buckets at 5× this, floor 5s) |
| `STEPS`             | number of ramp stages up to `MAX_VUS` (default 5)     |
| `P95_MS`            | p95 latency threshold in ms (default 500)             |
| `ERR_RATE`          | error-rate threshold, fraction (default 0.01 = 1%)    |

`P95_MS` and `ERR_RATE` **are** the operational definition of "max users": the
breakpoint is the first time window that crosses either. `scenarios/ramp.js`
applies them, and the report states which thresholds it judged against.

## Output

Each run writes to `reports/` (gitignored):

- `<id>_k6.csv` — k6 time series (latency, errors, VUs)
- `<id>_k6.log` — raw k6 terminal output, kept out of the normal console flow
- `<id>_k6_summary.json` — thresholds + pass/fail verdict
- `<id>_stats.csv` — container CPU/RAM over time
- `<id>_report.md` — the human-readable correlated report with KPI summary,
  threshold explanations, timeline, glossary, and VU breakpoint
- `<id>_logger.err` — remote logger's stderr (usually empty on a clean run)

When `just run` finishes, it also prints the key KPIs directly in the terminal:
test id, verdict, peak virtual users, breakpoint, worst p95 latency, worst error
rate, peak CPU, and peak memory.

On failure, debug context is captured on the PC in `debug/<id>/`.

## Example

The end of a real run, in the terminal:

```text
KPI summary:
- test id: ls-20260701-174508
- verdict: fail
- peak load: 191 virtual users
- breakpoint: 105 virtual users at 2026-07-01 17:46:25 CEST (p95 865.12 ms, errors 0.00%)
- worst p95 latency: 7450.05 ms
- worst error rate: 0.00%
- peak CPU: 10.27%
- peak memory: 2.06%
```

And the timeline from the matching `reports/<id>_report.md`, around the breakpoint:

| Time | Virtual users | p95 latency | Error rate | CPU | Memory | Memory used |
| ---- | ------------- | ----------- | ---------- | --- | ------ | ----------- |
| 2026-07-01 17:46:15 CEST | 91 | 461.44 ms | 0.00% | 4.19% | 1.96% | 5.012MiB / 256MiB |
| 2026-07-01 17:46:20 CEST | 98 | 285.44 ms | 0.00% | 4.30% | 1.97% | 5.055MiB / 256MiB |
| 2026-07-01 17:46:25 CEST | 105 | **865.12 ms** | 0.00% | 2.51% | 1.98% | 5.055MiB / 256MiB |
| 2026-07-01 17:46:30 CEST | 111 | **7239.75 ms** | 0.00% | 1.38% | 2.02% | 5.305MiB / 256MiB |

## Notes

- `docker stats` CPU% can exceed 100% (multi-core) — that's expected.
- Tested on bash 3.2+ (macOS default) and Linux.

## Running the tests

```bash
for t in tests/test_*.sh; do bash "$t" || exit 1; done
python3 -m unittest tests.test_merge
```

Or:

```bash
just test
```

## License

[GPL-3.0](LICENSE).
