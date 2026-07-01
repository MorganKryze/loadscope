# loadscope

Measure how many concurrent users a Dockerized service on a VPS sustains before
it crosses your quality thresholds, and track its CPU/RAM during the ramp — from
the correlated report you get at the end of every run.

Load is generated from your PC (not the VPS, so it doesn't bias the measurement).
See [`docs/SPEC.md`](docs/SPEC.md) and [`docs/decisions/`](docs/decisions/) for the design.

## Prerequisites

**PC:**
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
git clone <repo> && cd loadscope
cp config/target.env.example config/target.env
$EDITOR config/target.env   # set SSH_TARGET, SERVICE_CONTAINER, TARGET_URL, ...
```

## Usage

Run from the clone (default, zero install):

```bash
./loadscope preflight   # dry-check the environment
./loadscope run         # full run -> reports/<testid>_report.md
```

Regenerate a report from an existing run's artifacts:

```bash
./loadscope report --testid ls-20260701-120000
```

Optional — put it on your PATH:

```bash
ln -s "$(pwd)/loadscope" ~/.local/bin/loadscope   # ~/.local/bin must be on PATH
loadscope run                                     # now works from anywhere
```

## Configuration

All settings live in `config/target.env` (gitignored). CLI flags override it:

| Variable | Meaning |
|----------|---------|
| `SSH_TARGET` | `user@host` or a `~/.ssh/config` alias |
| `SERVICE_CONTAINER` | container name/id to watch with `docker stats` |
| `TARGET_URL` | HTTP URL of the service to load (as seen from the PC) |
| `TESTID_PREFIX` | prefix for generated testids (default `ls`) |
| `MAX_VUS` | ramp ceiling |
| `STAGE_DURATION` | per-stage duration |
| `CLOCK_SKEW_MAX_S` | tolerated PC↔VPS clock skew |
| `POLL_INTERVAL_S` | `docker stats` interval (also the report bucket size) |

The **thresholds** that define "max users" (p95 latency, error rate) live in
`scenarios/ramp.js` — the report always states which thresholds it judged against.

## Output

Each run writes to `reports/` (gitignored):

- `<id>_k6.csv` — k6 time series (latency, errors, VUs)
- `<id>_k6_summary.json` — thresholds + pass/fail verdict
- `<id>_stats.csv` — container CPU/RAM over time
- `<id>_report.md` — the correlated report with the VU breakpoint
- `<id>_logger.err` — remote logger's stderr (usually empty on a clean run)

On failure, debug context is captured on the PC in `debug/<id>/`.

## Notes

- `docker stats` CPU% can exceed 100% (multi-core) — that's expected.
- Tested on bash 3.2+ (macOS default) and Linux.

## Running the tests

```bash
for t in tests/test_*.sh; do bash "$t"; done
python3 -m unittest tests.test_merge
```
