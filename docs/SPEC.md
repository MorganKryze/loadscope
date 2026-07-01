# loadscope — Build Spec (v1)

The source of truth for building loadscope v1. It states *what* each component is
and *how* the pieces fit. For the *why* behind each fundamental choice, see the
[Architecture Decision Records](decisions/README.md); they are referenced inline
as `ADR-000X`.

---

## 1. Purpose

Measure **how many concurrent users a service sustains** before it crosses a
defined quality threshold, and **track that service's resource use** during the
ramp-up, so its configuration can be iterated and tuned.

- The service runs in a Docker container on a VPS.
- Load is generated from the local PC, not the VPS, so it does not bias the
  measurement (ADR-0001).
- The deliverable of a run is a **correlated report**: latency / errors / VUs
  (load side) aligned with CPU / RAM (service side) on one time axis.

**Definition of "max users":** not an absolute number. It is the VU count at the
point where the service crosses *our* thresholds (e.g. `p95 > 500ms` or
`error rate > 1%`). These thresholds are declared in the k6 scenario and are the
operational definition of "max" (ADR-0006).

---

## 2. Architecture

```text
┌─────────── PC (orchestrator) ───────────────┐        ┌──────── VPS ────────┐
│                                              │  SSH   │                     │
│  loadscope run                               │───────▶│  logger.sh (stdin)  │
│    ├─ preflight (validators)                 │        │    docker stats     │
│    ├─ open SSH ── stream stdout ◀────────────┼────────┤    → CSV on stdout  │
│    │     → reports/<id>_stats.csv            │        │                     │
│    ├─ k6 run (load) ──HTTP────────────────────────────▶  SERVICE (container)│
│    │     → reports/<id>_k6.csv + _summary.json│       │                     │
│    └─ merge.py → reports/<id>_report.md      │        └─────────────────────┘
└──────────────────────────────────────────────┘
```

Central principle: **the PC orchestrates everything.** It knows when the test
starts and ends (it launches k6), so it also drives the remote logger. The VPS
runs nothing on its own initiative.

---

## 3. Artifacts per run

All under `reports/`, prefixed `<id>_` (`reports/` is gitignored):

| Artifact | Source | Role |
|----------|--------|------|
| `<id>_k6.csv` | `k6 --out csv` | time series: `http_req_duration`, `http_req_failed`, `vus` gauge, epoch-stamped, tagged `testid` |
| `<id>_k6_summary.json` | k6 `handleSummary` | thresholds (defined once in `ramp.js`) + pass/fail verdict |
| `<id>_stats.csv` | `logger.sh` (streamed) | container CPU/RAM, VPS-side epoch + `testid` |
| `<id>_report.md` | `merge.py` | final correlated report |

See ADR-0006 for why the time series *and* the summary are both needed.

---

## 4. Component contracts

### `scenarios/ramp.js` (k6)

- Executor `ramping-vus`: ramps from 0 to a configurable ceiling in stages.
- **`thresholds`** are the operational definition of "max" (e.g.
  `http_req_duration: ['p(95)<500']`, `http_req_failed: ['rate<0.01']`). This is
  the single place where "acceptable quality" lives.
- Target URL, VU ceiling, and stage duration are parameterized via k6 env vars
  (`-e`), fed from the config.
- Outputs: `--out csv=reports/<id>_k6.csv` for the time series, and a
  `handleSummary` that writes `reports/<id>_k6_summary.json`. No Prometheus
  dependency.

### `remote/logger.sh`

- Loop: `docker stats --no-stream --format '...'` on the target container at a
  fixed interval.
- Each line prefixed with a **VPS-side epoch timestamp** and the **`testid`**.
- Writes to **stdout only** (streamed to the PC). CSV header as the first line.
- **Drop the first sample** (the first `docker stats` read is noise).
- `docker stats` may show CPU% > 100 (multi-core sum) — expected; document it, do
  not "fix" it.
- Received by the VPS via `ssh ... 'bash -s -- <args>' < remote/logger.sh` — never
  placed on the VPS disk (ADR-0002, ADR-0003).

### `lib/preflight.sh` (validators, fail-fast, in order)

1. k6 installed locally.
2. `config/target.env` present and complete.
3. **`TARGET_URL` reachable from the PC** (`curl -sf`) — clearer, earlier error
   than letting k6 fail.
4. SSH reachable (`BatchMode=yes`, no interactive prompt).
5. Docker available on the VPS.
6. Target container **exists and is running**.
7. **Clock skew PC↔VPS** under `CLOCK_SKEW_MAX_S`, measured RTT-correctly
   (ADR-0004).

Each validator prints *what* failed and *how* to fix it. Abort at the first
failure.

### `lib/run.sh` (orchestrator)

1. Load config → run `preflight.sh` (abort on failure; nothing started, so no
   debug needed).
2. Generate a unique timestamped `testid` (unless `--testid` is given).
3. Arm an exit `trap`: past this point, a failure captures `debug/<id>/` **on the
   PC** (failing stderr + remote `docker ps` / `docker inspect`). Success → nothing
   to clean, the VPS is already clean (ADR-0005).
4. Open SSH, start `logger.sh` streaming → `reports/<id>_stats.csv`.
5. Run k6 with the **same `testid`** → `reports/<id>_k6.csv` +
   `reports/<id>_k6_summary.json`.
6. k6 finishes → close SSH (the logger dies automatically).
7. Call `merge.py` → `reports/<id>_report.md`.

### `lib/merge.py` (the core value)

- Inputs: `<id>_k6.csv`, `<id>_k6_summary.json`, `<id>_stats.csv`.
- Pure Python 3 stdlib (`csv`, `json`), no third-party deps (ADR-0007).
- **Temporal join:** bucket both CSVs into fixed time windows (default: the stats
  poll interval, or a small multiple, to absorb sampling jitter). Read VU per
  window from the `vus` gauge.
- Output `reports/<id>_report.md`: for each VU stage, the p95 latency, error rate,
  and matching CPU/RAM; then the **breakpoint** (first window that crosses a
  threshold from the summary) and the **resource state at that point** (CPU-bound?
  RAM-bound?). The report states the thresholds it judged against.
- Tolerates slight sampling offset between the two streams (nearest/bucket on
  time).

---

## 5. Repo structure

```text
loadscope/
├── loadscope              # CLI dispatcher (executable, repo root)
├── README.md              # prerequisites, k6 install, CLI usage (2 modes)
├── .gitignore             # reports/ and debug/ ignored
├── config/
│   └── target.env.example # SSH target, service container, testid prefix, thresholds
├── scenarios/
│   └── ramp.js            # k6: ramping-vus + thresholds (= the "max" definition)
├── remote/
│   └── logger.sh          # docker stats → epoch-stamped CSV on stdout (pushed via stdin)
├── lib/
│   ├── preflight.sh       # validators (fail-fast)
│   ├── run.sh             # `run` command logic (orchestrator)
│   └── merge.py           # k6 CSV + summary + stats CSV → markdown report
├── docs/
│   ├── SPEC.md            # this file
│   └── decisions/         # ADRs
├── reports/               # outputs (gitignored)
└── debug/                 # captured only on failure (gitignored)
```

`loadscope` (root) is a thin dispatcher: it parses the subcommand + global
options, sources the config, then delegates to `lib/*.sh`. All logic lives in
`lib/` (ADR-0008).

---

## 6. CLI

```text
loadscope <command> [options]

Commands:
  run         Preflight + remote logger + k6 + merge → final report
  preflight   Run only the validators (environment dry-check)
  report      Regenerate the markdown report from an existing <testid>'s artifacts
  help        Show help

Global options:
  -c, --config <path>    Config file (default: config/target.env)
  -s, --scenario <path>  k6 scenario (default: scenarios/ramp.js)
      --testid <id>      Force a testid (default: generated, timestamped)
```

CLI flags override config values.

### Two usage modes

1. **From the clone (default, zero install):**
   ```bash
   git clone <repo> && cd loadscope
   cp config/target.env.example config/target.env   # then edit
   ./loadscope run
   ```
2. **PATH symlink (optional):**
   ```bash
   ln -s "$(pwd)/loadscope" ~/.local/bin/loadscope   # ~/.local/bin on PATH
   loadscope run                                     # works from anywhere
   ```

---

## 7. Config (`config/target.env.example`)

```bash
SSH_TARGET=""          # user@host (or a ~/.ssh/config alias)
SERVICE_CONTAINER=""   # name/id of the Docker container to watch
TARGET_URL=""          # HTTP URL of the service to load (as seen from the PC)
TESTID_PREFIX="ls"     # testid prefix
MAX_VUS="200"          # ramp ceiling
STAGE_DURATION="30s"   # per-stage duration
CLOCK_SKEW_MAX_S="2"   # tolerated clock skew (validator, ADR-0004)
POLL_INTERVAL_S="1"    # docker stats interval
```

The CLI sources this file; CLI flags win over the config. The real
`config/target.env` is gitignored; only `.example` is committed. No secrets in the
repo.

---

## 8. v1 scope vs later

**In v1:** the CLI (`run`, `preflight`, `report`), the 7 validators, streamed CSV,
the merged report, and one resource source — `docker stats` on the container.

**Out of v1 (backlog, ADR-0009):** host-global metrics (`/proc/stat`, `vmstat`);
a Prometheus + Grafana + node_exporter stack; more aggressive no-trace cleanup
(nothing to clean on the VPS in v1 anyway).

---

## 9. Prerequisites

- **PC:** k6, an SSH client, Python 3 (for `merge.py`), key-based SSH access to
  the VPS (no interactive password — required by `BatchMode`).
- **VPS:** Docker installed and running, the target service running in a
  container, SSH access.
- **Clocks:** PC and VPS NTP-synced (validator 7 checks it; NTP is the fix on
  failure).

---

## 10. Rigor notes (do not forget at build time)

- `docker stats` CPU% can exceed 100 (multi-core) — expected; document, do not
  normalize.
- Always drop the first `docker stats` sample.
- "max users" only means anything relative to the `ramp.js` thresholds — surface
  them in the report so the reader knows what the verdict was rendered against.
- Portable symlink-resolution loop for CLI path resolution — **not** `readlink -f`
  (absent on macOS). Scripts target bash 3.2+ (macOS default).
- No secrets in the repo: the real `config/target.env` is gitignored; only
  `.example` is committed.
