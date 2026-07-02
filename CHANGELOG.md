# Changelog

## [1.1.1] - 2026-07-02

### Fixed

- CI: also exclude SC2317, the code older shellcheck versions emit for the `ui.sh` fallback false positive; the first workflow run was red because of it.
- A non-numeric `POLL_INTERVAL_S` now fails before any load runs, with a clear message.
- `run` warns when the stats stream stayed header-only (logger connected, no samples).

### Added

- Tests: `wait_for_file` mid-poll case; `--out`-only and `--kpis`-only CLI paths.

## [1.1.0] - 2026-07-02

### Added

- `run` and `report` print a console KPI summary.
- Report: executive summary, timeline/threshold explanations, glossary, timezone-stamped times.
- Config knobs `STEPS`, `P95_MS`, `ERR_RATE`: documented, and `run` passes them to k6.
- Readiness gate: `run` aborts if the remote stats logger never connects.
- CI: shellcheck + full test suite on pushes to main and every PR.

### Fixed

- `report` regenerated reports with a different time bucket than the original run.
- `just test` masked failures in all but the last suite.
- An option given without its value now reports `missing value` instead of an unbound-variable error.

### Changed

- Raw k6 output goes to `reports/<id>_k6.log`; the console shows loadscope's own progress and KPIs.

## [1.0.0] - 2026-07-01

Initial release: `run` / `preflight` / `report` / `setup` CLI, streamed
`docker stats` logger over SSH, k6 ramp scenario, correlated Markdown report.
