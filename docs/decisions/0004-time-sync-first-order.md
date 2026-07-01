# ADR-0004: Time synchronization is a first-order requirement

- Status: Accepted
- Date: 2026-07-01

## Context

Two timelines must be alignable on one time axis: k6 on the PC, and the stats CSV
from the VPS. Without a shared axis, a claim like "at N VUs the CPU saturates" is
noise. This is the requirement that makes this kind of project fail silently,
because it is the step most people forget.

## Decision

- Both sides emit **UNIX epoch** timestamps.
- A common **`testid`** is injected into k6 (`--tag testid=<id>`) and into every
  CSV line, as a cross-check guard that the two artifacts belong to the same run.
- A preflight **clock-skew validator** bounds PC↔VPS drift below
  `CLOCK_SKEW_MAX_S`. It accounts for the SSH round-trip:

  ```
  t_before = date +%s        (PC)
  vps_time = ssh ... date +%s (VPS)
  t_after  = date +%s        (PC)
  require: t_before - SKEW <= vps_time <= t_after + SKEW
  ```

  A naive `pc_time - vps_time` includes the SSH round-trip time and produces
  false positives.

## Consequences

- Correlation is meaningful: the report can state "at VU stage X the thresholds
  broke while CPU was Y%."
- Both hosts must be NTP-synced. The validator checks it; NTP is the fix on
  failure.
- `date +%s` is whole seconds, so sub-second skew is invisible. Fine for 30s
  stages with a 2s default tolerance.

## Alternatives rejected

- **Relative time from test start:** fragile across two hosts with independent
  clocks and independent start moments.
- **Naive `pc - vps` skew check:** includes SSH RTT; unreliable.
