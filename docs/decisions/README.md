# Architecture Decision Records

Each file records one fundamental decision: its context, the decision, its
consequences, and the alternatives rejected. They are the *why* behind
[`../SPEC.md`](../SPEC.md) (the *what/how*).

| ADR | Decision |
|-----|----------|
| [0001](0001-load-from-pc.md) | Load is generated from the PC, not the VPS |
| [0002](0002-logger-via-ssh-stdin.md) | Logger pushed via SSH stdin, never on VPS disk |
| [0003](0003-stream-csv-vps-timestamp.md) | CSV streamed to the PC, epoch stamped VPS-side, nothing on the VPS |
| [0004](0004-time-sync-first-order.md) | Time synchronization is a first-order requirement |
| [0005](0005-no-trace-debug-pc-side.md) | No-trace by default; debug captured PC-side on failure |
| [0006](0006-k6-timeseries-plus-summary.md) | k6 output = time-series CSV + summary JSON |
| [0007](0007-merge-stdlib-only.md) | `merge.py` is pure Python stdlib, no third-party deps |
| [0008](0008-cli-clone-first-dispatcher.md) | CLI is a self-locating bash dispatcher, run from the clone |
| [0009](0009-v1-scope-single-resource-source.md) | v1 scope: a single resource source (`docker stats`) |

Status of all records: **Accepted** (2026-07-01).
