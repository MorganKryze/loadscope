# ADR-0003: CSV streamed to the PC, epoch stamped VPS-side, nothing on the VPS

- Status: Accepted
- Date: 2026-07-01

## Context

`docker stats` output must reach the PC as a timestamped CSV aligned to the k6
timeline. It could be buffered to a file on the VPS and fetched afterward, or
streamed live. And each line must carry a timestamp — stamped either on the VPS
at sample time, or on the PC as the line arrives.

## Decision

`logger.sh` writes CSV to `stdout` only; SSH streams it to the PC into
`reports/<id>_stats.csv`. Each line is stamped with a UNIX epoch taken **on the
VPS at sample time**, not on the PC at arrival.

## Consequences

- Zero VPS disk footprint. If SSH drops, the logger dies with it — free cleanup,
  no PID files, no temp files, no `scp` to retrieve.
- **Robust timestamps.** Stamping at sample time on the VPS means a line
  delivered late still carries its true sample time. SSH and pipe buffering can
  deliver lines in bursts; PC-arrival stamping would collapse a whole burst onto
  the flush instant — silently wrong. This is the decisive reason for VPS-side
  stamping, not a mere detail.
- The VPS clock must be trusted. Its skew versus the PC is bounded by the
  clock-skew validator — see [0004](0004-time-sync-first-order.md).
- The measurement is host-side: `docker stats` runs outside the container's
  cgroup, so it does not pollute the container's own CPU/RAM numbers.

## Implementation notes

- Use `docker stats --no-stream --format ...` in a loop, **not** streaming mode:
  streaming mode emits ANSI redraw sequences that corrupt CSV.
- bash's `echo` builtin issues one `write()` per line (no stdio buffering), so
  lines stream promptly without needing `stdbuf`.

## Alternatives rejected

- **Buffer to a file on the VPS, then `scp`:** leaves a trace, needs cleanup, no
  live view, and loses data if the run aborts.
- **Stamp on the PC at line arrival:** simpler, but corrupted by SSH/pipe
  buffering bursts.
