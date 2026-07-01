# ADR-0005: No-trace by default; debug captured PC-side on failure

- Status: Accepted
- Date: 2026-07-01

## Context

Nominal runs should leave nothing on the VPS. But failures still need enough
context to iterate on the service config.

## Decision

In nominal operation, nothing is written to the VPS — the streaming design
(see [0003](0003-stream-csv-vps-timestamp.md)) already guarantees this. Validators
guard each step. On failure *after* the test has started, `run.sh`'s exit trap
captures context **on the PC** into `debug/<id>/`:

- the failing step's stderr;
- a remote state snapshot: `docker ps` and `docker inspect <container>`.

On success there is nothing to clean — the VPS is already clean.

## Consequences

- One simple rule to reason about: **the VPS is always clean; debug is always
  local.**
- Deliberately minimal: one trap, one directory, three files. Extend only if a
  step turns out to need richer capture.
- Preflight failures happen before anything starts, so they need no debug
  capture — just a clear error message.

## Alternatives rejected

- **Verbose logging on the VPS:** creates traces to clean and couples debug to
  the measured host.
- **No failure capture at all:** makes config iteration painful.
