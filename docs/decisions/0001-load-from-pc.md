# ADR-0001: Load is generated from the PC, not the VPS

- Status: Accepted
- Date: 2026-07-01

## Context

We measure how many concurrent users a containerized service on a VPS sustains
before it crosses defined quality thresholds, and we track the service's CPU/RAM
during the ramp-up. Generating load itself consumes CPU and RAM. If the load
generator ran on the VPS, it would compete with the service for the very
resources we are trying to measure.

## Decision

The load generator (k6) runs on the local PC and hits the service over HTTP via
`TARGET_URL`. The PC is the orchestrator: it starts and stops the test, drives
the remote stats logger, and owns every artifact. The VPS runs nothing on its
own initiative.

## Consequences

- Clean signal: the VPS's CPU/RAM reflects the service (plus `docker stats` host
  overhead), not the load tool.
- The service must be HTTP-reachable from the PC (public port or tunnel). This is
  enforced by a preflight reachability check.
- The PC→service network path adds latency to measurements. This is the real
  user-perceived path, so it is acceptable and even desirable.
- The PC must have enough capacity to generate the target load. If the PC is the
  bottleneck, results are invalid. Detecting this is out of scope for v1; it is
  the operator's responsibility.

## Alternatives rejected

- **Load from the VPS (localhost):** removes network latency but pollutes the
  measured resources — defeats the purpose.
- **A third, separate load box:** more infrastructure than v1 needs.
