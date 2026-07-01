# ADR-0009: v1 scope — a single resource source (`docker stats`)

- Status: Accepted
- Date: 2026-07-01

## Context

Resource visibility could range from a single `docker stats` source to a full
Prometheus + Grafana + node_exporter stack.

## Decision

v1 ships **one** resource source: `docker stats` on the target container. Plus the
CLI (`run` / `preflight` / `report`), the validators, the streamed CSV, and the
merged report. Host-global metrics and a Prometheus stack are explicitly
deferred.

## Consequences

- Minimal moving parts; no agents to deploy on the VPS.
- The container-level view cannot tell whether *another* host process is starving
  the service. Acceptable for v1; revisit only if container-level diagnosis
  proves insufficient.

## Alternatives rejected (deferred, not forever)

- **Host metrics (`/proc/stat`, `vmstat`):** to detect if something else is
  eating the box. Add only if the container view proves insufficient.
- **Prometheus + Grafana + node_exporter:** real-time correlation and comparable
  multi-run history. Add only if intensive iteration demands it.
