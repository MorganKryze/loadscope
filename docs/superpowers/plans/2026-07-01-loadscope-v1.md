# loadscope v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a clone-first CLI that ramps HTTP load (k6) from the PC against a Dockerized service on a VPS, streams the container's `docker stats` back over SSH, and merges both timelines into a Markdown report that locates the VU breakpoint.

**Architecture:** A thin bash dispatcher (`loadscope`) delegates to `lib/*.sh`. `run` streams a stdin-pushed `logger.sh` on the VPS (CSV to stdout → PC), runs k6 (`--out csv` + `handleSummary` JSON), then a stdlib-only `merge.py` time-buckets the two CSVs and the summary into one report. See `docs/SPEC.md` and `docs/decisions/`.

**Tech Stack:** bash (3.2+), k6 (JS scenario), Python 3 stdlib (`csv`, `json`, `unittest`), SSH, Docker (`docker stats` on the VPS).

## Global Constraints

- **Language:** all code, comments, CLI messages, and docs in **English**.
- **bash 3.2+ compatible** (macOS default shell): no associative arrays (`declare -A`), no `readlink -f`, no `${arr[@]}` on a possibly-empty array under `set -u`. Use a portable symlink-resolution loop.
- **No third-party deps:** `merge.py` uses only the Python 3 stdlib. Tests use `unittest` (stdlib). No `pip install`. (ADR-0007)
- **No global install:** the tool runs from the clone; a PATH symlink is optional and must keep internal relative paths working. (ADR-0008)
- **No secrets committed:** real `config/target.env` is gitignored; only `.example` is committed.
- **Every bash file passes `shellcheck`.**
- **Artifact names** (under `reports/`, gitignored): `<id>_stats.csv`, `<id>_k6.csv`, `<id>_k6_summary.json`, `<id>_report.md`, `<id>_logger.err`.
- **CSV field contract — stats:** header `epoch,testid,cpu_perc,mem_usage,mem_perc`; `cpu_perc`/`mem_perc` are strings like `45.30%`; `mem_usage` like `12.3MiB / 1.944GiB`.
- **k6 CSV** is parsed by header name via `csv.DictReader` (columns include `metric_name,timestamp,metric_value,extra_tags`); custom `testid` tag lands in `extra_tags`.
- **Summary JSON schema:** `{"testid": str, "verdict": "pass"|"fail", "thresholds": {metric: {source: {"ok": bool}}}}`.

---

## Task 1: Repo scaffolding (gitignore + example config)

**Files:**
- Create: `.gitignore`
- Create: `config/target.env.example`

**Interfaces:**
- Produces: the config variable names every later task reads: `SSH_TARGET`, `SERVICE_CONTAINER`, `TARGET_URL`, `TESTID_PREFIX`, `MAX_VUS`, `STAGE_DURATION`, `CLOCK_SKEW_MAX_S`, `POLL_INTERVAL_S`.

- [ ] **Step 1: Create `.gitignore`**

```gitignore
reports/
debug/
config/target.env
```

- [ ] **Step 2: Create `config/target.env.example`**

```bash
# Copy to config/target.env and fill in. This file (the .example) is the only
# config committed to git; the real config/target.env is gitignored.

SSH_TARGET=""          # user@host (or a ~/.ssh/config alias)
SERVICE_CONTAINER=""   # name/id of the Docker container to watch
TARGET_URL=""          # HTTP URL of the service to load (as seen from the PC)
TESTID_PREFIX="ls"     # testid prefix
MAX_VUS="200"          # ramp ceiling
STAGE_DURATION="30s"   # per-stage duration
CLOCK_SKEW_MAX_S="2"   # tolerated PC<->VPS clock skew, seconds
POLL_INTERVAL_S="1"    # docker stats poll interval, seconds
```

- [ ] **Step 3: Verify gitignore works**

Run: `mkdir -p reports && touch reports/x && git status --porcelain reports/`
Expected: no output (reports/ ignored). Then `rm reports/x`.

- [ ] **Step 4: Commit**

```bash
git add .gitignore config/target.env.example
git commit -m "chore: scaffolding — gitignore and example config"
```

---

## Task 2: CLI dispatcher (`loadscope`)

**Files:**
- Create: `loadscope` (executable, repo root)
- Test: `tests/test_dispatcher.sh`

**Interfaces:**
- Produces: exported env for delegated commands — `SCRIPT_DIR` (repo root, symlink-resolved), `CONFIG`, `SCENARIO`, `TESTID`; and, for `run`/`preflight`/`report`, all config vars sourced into the environment.
- Consumes: `lib/run.sh` (`run_main`, `report_main`) and `lib/preflight.sh` (`preflight_main`) — defined in later tasks; this task ships a dispatcher that sources them.

- [ ] **Step 1: Write the failing test**

```bash
#!/usr/bin/env bash
# tests/test_dispatcher.sh — run: bash tests/test_dispatcher.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0

# help works and mentions the subcommands
out="$("$ROOT/loadscope" help 2>&1)"
echo "$out" | grep -q "run" || { echo "FAIL: help missing 'run'"; fail=1; }
echo "$out" | grep -q "preflight" || { echo "FAIL: help missing 'preflight'"; fail=1; }

# unknown command exits non-zero
if "$ROOT/loadscope" bogus >/dev/null 2>&1; then echo "FAIL: bogus cmd exited 0"; fail=1; fi

# symlink resolution: invoking via a symlink still finds repo files
tmp="$(mktemp -d)"; ln -s "$ROOT/loadscope" "$tmp/ls-link"
out="$("$tmp/ls-link" help 2>&1)"
echo "$out" | grep -q "run" || { echo "FAIL: symlink invocation broke"; fail=1; }
rm -rf "$tmp"

[ "$fail" -eq 0 ] && echo "PASS test_dispatcher"
exit "$fail"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `bash tests/test_dispatcher.sh`
Expected: FAIL (no `loadscope` file yet).

- [ ] **Step 3: Write `loadscope`**

```bash
#!/usr/bin/env bash
set -euo pipefail

# Resolve this script's real path, following symlinks (portable: macOS + Linux).
# ponytail: hand-rolled because macOS has no `readlink -f`.
src="$0"
while [ -h "$src" ]; do
  dir="$(cd -P "$(dirname "$src")" && pwd)"
  src="$(readlink "$src")"
  case "$src" in /*) ;; *) src="$dir/$src" ;; esac
done
SCRIPT_DIR="$(cd -P "$(dirname "$src")" && pwd)"

CONFIG="$SCRIPT_DIR/config/target.env"
SCENARIO="$SCRIPT_DIR/scenarios/ramp.js"
TESTID=""

usage() {
  cat <<'EOF'
loadscope <command> [options]

Commands:
  run         Preflight + remote logger + k6 + merge -> final report
  preflight   Run only the validators (environment dry-check)
  report      Regenerate the report from an existing --testid's artifacts
  help        Show this help

Options:
  -c, --config <path>    Config file (default: config/target.env)
  -s, --scenario <path>  k6 scenario (default: scenarios/ramp.js)
      --testid <id>      Force a testid (default: generated, timestamped)
EOF
}

cmd="${1:-help}"
[ "$#" -gt 0 ] && shift

while [ "$#" -gt 0 ]; do
  case "$1" in
    -c|--config)   CONFIG="$2"; shift 2 ;;
    -s|--scenario) SCENARIO="$2"; shift 2 ;;
    --testid)      TESTID="$2"; shift 2 ;;
    -h|--help)     usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

case "$cmd" in
  run|preflight|report)
    if [ ! -f "$CONFIG" ]; then
      echo "config not found: $CONFIG" >&2
      echo "  fix: cp config/target.env.example config/target.env  (then edit)" >&2
      exit 1
    fi
    set -a; . "$CONFIG"; set +a
    ;;
esac

export SCRIPT_DIR CONFIG SCENARIO TESTID

case "$cmd" in
  run)       . "$SCRIPT_DIR/lib/run.sh";       run_main ;;
  report)    . "$SCRIPT_DIR/lib/run.sh";       report_main ;;
  preflight) . "$SCRIPT_DIR/lib/preflight.sh"; preflight_main ;;
  help|-h|--help) usage ;;
  *) echo "unknown command: $cmd" >&2; usage >&2; exit 1 ;;
esac
```

- [ ] **Step 4: Make executable and stub the sourced libs so help/symlink tests pass**

The test only exercises `help`, `bogus`, and symlink resolution — none source the libs. But `shellcheck` and later tasks need the lib files to exist. Create minimal stubs (replaced in Tasks 4 and 7):

Run:
```bash
chmod +x loadscope
mkdir -p lib
printf '%s\n' '#!/usr/bin/env bash' 'preflight_main() { echo "stub"; }' > lib/preflight.sh
printf '%s\n' '#!/usr/bin/env bash' 'run_main() { echo "stub"; }' 'report_main() { echo "stub"; }' > lib/run.sh
```

- [ ] **Step 5: Run test to verify it passes**

Run: `bash tests/test_dispatcher.sh`
Expected: `PASS test_dispatcher`.

- [ ] **Step 6: Shellcheck**

Run: `shellcheck loadscope`
Expected: no output (clean).

- [ ] **Step 7: Commit**

```bash
git add loadscope tests/test_dispatcher.sh lib/preflight.sh lib/run.sh
git commit -m "feat: CLI dispatcher with portable symlink resolution"
```

---

## Task 3: Remote logger (`remote/logger.sh`)

**Files:**
- Create: `remote/logger.sh`
- Test: `tests/test_logger.sh`

**Interfaces:**
- Consumes: positional args `$1=container`, `$2=poll_interval_s`, `$3=testid` (passed via `ssh 'bash -s -- ...'`).
- Produces: CSV on stdout, header `epoch,testid,cpu_perc,mem_usage,mem_perc`, one row per poll after the first sample is dropped.

- [ ] **Step 1: Write the failing test**

The test replaces `docker` with a fake on `PATH` so it runs without a container, and checks header + first-sample-drop + epoch/testid columns.

```bash
#!/usr/bin/env bash
# tests/test_logger.sh — run: bash tests/test_logger.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0
tmp="$(mktemp -d)"

# fake `docker`: prints a fixed stats line; ignores args
cat > "$tmp/docker" <<'EOF'
#!/usr/bin/env bash
echo "45.30%,12.3MiB / 1.944GiB,0.62%"
EOF
chmod +x "$tmp/docker"

# run logger for ~2 polls then stop it
PATH="$tmp:$PATH" bash "$ROOT/remote/logger.sh" mycontainer 1 ls-test > "$tmp/out.csv" &
lpid=$!
sleep 3
kill "$lpid" 2>/dev/null; wait "$lpid" 2>/dev/null

head -1 "$tmp/out.csv" | grep -qx "epoch,testid,cpu_perc,mem_usage,mem_perc" || { echo "FAIL: bad header"; fail=1; }
# at least one data row, carrying testid and a % cpu value
data="$(tail -n +2 "$tmp/out.csv" | head -1)"
echo "$data" | grep -q ",ls-test,45.30%," || { echo "FAIL: bad data row: $data"; fail=1; }
# epoch column is 10-digit unix seconds
echo "$data" | grep -qE '^[0-9]{10},' || { echo "FAIL: no epoch: $data"; fail=1; }

rm -rf "$tmp"
[ "$fail" -eq 0 ] && echo "PASS test_logger"
exit "$fail"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `bash tests/test_logger.sh`
Expected: FAIL (no `remote/logger.sh`).

- [ ] **Step 3: Write `remote/logger.sh`**

```bash
#!/usr/bin/env bash
# Pushed to the VPS via `ssh 'bash -s -- <container> <interval> <testid>' < this`.
# Emits container docker-stats as epoch-stamped CSV on stdout. Never written to disk.
set -eu

container="${1:?container required}"
interval="${2:-1}"
testid="${3:-}"

echo "epoch,testid,cpu_perc,mem_usage,mem_perc"

first=1
while true; do
  # --no-stream: one snapshot (streaming mode emits ANSI redraws that corrupt CSV).
  line="$(docker stats --no-stream --format '{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}}' "$container" 2>/dev/null)" || line=""
  if [ -n "$line" ]; then
    if [ "$first" -eq 1 ]; then
      first=0   # ponytail: drop the first docker-stats sample — it's noise.
    else
      echo "$(date +%s),${testid},${line}"
    fi
  fi
  sleep "$interval"
done
```

- [ ] **Step 4: Run test to verify it passes**

Run: `bash tests/test_logger.sh`
Expected: `PASS test_logger`.

- [ ] **Step 5: Shellcheck**

Run: `shellcheck remote/logger.sh`
Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add remote/logger.sh tests/test_logger.sh
git commit -m "feat: remote docker-stats logger (CSV to stdout, first sample dropped)"
```

---

## Task 4: Preflight validators (`lib/preflight.sh`)

**Files:**
- Modify: `lib/preflight.sh` (replace the Task 2 stub)
- Test: `tests/test_preflight.sh`

**Interfaces:**
- Consumes: config env vars (`SSH_TARGET`, `SERVICE_CONTAINER`, `TARGET_URL`, `CLOCK_SKEW_MAX_S`), sourced by the dispatcher.
- Produces: `preflight_main` (runs all 7 checks, exits 1 on first failure); `skew_ok before vps after max` (pure, testable).

- [ ] **Step 1: Write the failing test (skew logic)**

```bash
#!/usr/bin/env bash
# tests/test_preflight.sh — run: bash tests/test_preflight.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT/lib/preflight.sh"
fail=0

# within tolerance: vps between before-max and after+max
if skew_ok 1000 1001 1002 2; then :; else echo "FAIL: in-tolerance rejected"; fail=1; fi
# vps too far ahead
if skew_ok 1000 1010 1002 2; then echo "FAIL: skew-ahead accepted"; fail=1; fi
# vps too far behind
if skew_ok 1000 990 1002 2; then echo "FAIL: skew-behind accepted"; fail=1; fi
# RTT-tolerant: vps == after is fine within max
if skew_ok 1000 1003 1002 2; then :; else echo "FAIL: after+max boundary rejected"; fail=1; fi

[ "$fail" -eq 0 ] && echo "PASS test_preflight"
exit "$fail"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `bash tests/test_preflight.sh`
Expected: FAIL (`skew_ok` not defined — the stub has no such function).

- [ ] **Step 3: Write `lib/preflight.sh`**

```bash
#!/usr/bin/env bash
# Sourced by the dispatcher (config already in env). Fail-fast validators.

pf_ok()   { echo "  ok  $1"; }
pf_fail() { echo "  !!  $1" >&2; [ -n "${2:-}" ] && echo "      fix: $2" >&2; exit 1; }

# skew_ok <before> <vps> <after> <max> : VPS time must fall within the PC
# measurement window widened by max on both sides (absorbs SSH round-trip).
skew_ok() { [ "$2" -ge "$(( $1 - $4 ))" ] && [ "$2" -le "$(( $3 + $4 ))" ]; }

_check_skew() {
  local max="${CLOCK_SKEW_MAX_S:-2}" before after vps
  before="$(date +%s)"
  vps="$(ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_TARGET" 'date +%s' 2>/dev/null)" \
    || pf_fail "clock skew" "cannot read VPS time over SSH"
  after="$(date +%s)"
  if skew_ok "$before" "$vps" "$after" "$max"; then
    pf_ok "clock skew within ${max}s"
  else
    pf_fail "clock skew > ${max}s (PC ~${before}, VPS ${vps})" "sync NTP on both hosts"
  fi
}

preflight_main() {
  echo "preflight:"

  command -v k6 >/dev/null 2>&1 \
    && pf_ok "k6 installed" \
    || pf_fail "k6 installed" "https://grafana.com/docs/k6/latest/set-up/install-k6/"

  { [ -n "${SSH_TARGET:-}" ] && [ -n "${SERVICE_CONTAINER:-}" ] && [ -n "${TARGET_URL:-}" ]; } \
    && pf_ok "config complete" \
    || pf_fail "config complete" "set SSH_TARGET, SERVICE_CONTAINER, TARGET_URL in the config"

  curl -sf -o /dev/null --max-time 5 "$TARGET_URL" \
    && pf_ok "TARGET_URL reachable ($TARGET_URL)" \
    || pf_fail "TARGET_URL reachable ($TARGET_URL)" "is the service up and the port exposed to the PC?"

  ssh -o BatchMode=yes -o ConnectTimeout=5 "$SSH_TARGET" true 2>/dev/null \
    && pf_ok "SSH reachable ($SSH_TARGET)" \
    || pf_fail "SSH reachable ($SSH_TARGET)" "key-based SSH must work without a password prompt"

  ssh -o BatchMode=yes "$SSH_TARGET" 'command -v docker >/dev/null' 2>/dev/null \
    && pf_ok "docker on VPS" \
    || pf_fail "docker on VPS" "install/start Docker on the VPS"

  if ssh -o BatchMode=yes "$SSH_TARGET" "docker inspect -f '{{.State.Running}}' '$SERVICE_CONTAINER' 2>/dev/null" | grep -q true; then
    pf_ok "container '$SERVICE_CONTAINER' running"
  else
    pf_fail "container '$SERVICE_CONTAINER' running" "start it, or fix SERVICE_CONTAINER"
  fi

  _check_skew
  echo "preflight: all checks passed"
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `bash tests/test_preflight.sh`
Expected: `PASS test_preflight`.

- [ ] **Step 5: Shellcheck**

Run: `shellcheck lib/preflight.sh`
Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add lib/preflight.sh tests/test_preflight.sh
git commit -m "feat: preflight validators with RTT-correct clock-skew check"
```

---

## Task 5: k6 scenario (`scenarios/ramp.js`)

**Files:**
- Create: `scenarios/ramp.js`

**Interfaces:**
- Consumes env: `TARGET_URL`, `MAX_VUS`, `STAGE_DURATION`, `STEPS` (optional, default 5), `P95_MS` (optional, default 500), `ERR_RATE` (optional, default 0.01), `TESTID`, `SUMMARY_OUT`.
- Produces: time-series via `--out csv` (set by `run.sh`), and a summary JSON written by `handleSummary` to `$SUMMARY_OUT` matching the schema in Global Constraints.

- [ ] **Step 1: Write `scenarios/ramp.js`**

```javascript
import http from 'k6/http';
import { sleep } from 'k6';

function buildStages() {
  const max = parseInt(__ENV.MAX_VUS || '200', 10);
  const dur = __ENV.STAGE_DURATION || '30s';
  const steps = parseInt(__ENV.STEPS || '5', 10);
  const stages = [];
  for (let i = 1; i <= steps; i++) {
    stages.push({ target: Math.round((max * i) / steps), duration: dur });
  }
  return stages;
}

export const options = {
  scenarios: {
    ramp: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: buildStages(),
      gracefulRampDown: '0s',
    },
  },
  // These thresholds ARE the operational definition of "max users".
  thresholds: {
    http_req_duration: ['p(95)<' + (__ENV.P95_MS || '500')],
    http_req_failed: ['rate<' + (__ENV.ERR_RATE || '0.01')],
  },
};

export default function () {
  http.get(__ENV.TARGET_URL);
  sleep(1);
}

export function handleSummary(data) {
  const out = { testid: __ENV.TESTID || '', verdict: 'pass', thresholds: {} };
  for (const name of Object.keys(data.metrics)) {
    const th = data.metrics[name].thresholds;
    if (!th) continue;
    out.thresholds[name] = {};
    for (const src of Object.keys(th)) {
      out.thresholds[name][src] = { ok: th[src].ok };
      if (!th[src].ok) out.verdict = 'fail';
    }
  }
  const path = __ENV.SUMMARY_OUT || 'summary.json';
  const res = {};
  res[path] = JSON.stringify(out, null, 2);
  return res;
}
```

- [ ] **Step 2: Validate it compiles (no target needed)**

Run: `k6 archive -O /tmp/ramp.tar scenarios/ramp.js && echo COMPILE_OK && rm -f /tmp/ramp.tar`
Expected: `COMPILE_OK` (k6 parses and archives the script).
(If `k6` is not installed, install it first — this is the only step in the plan that needs the k6 binary.)

- [ ] **Step 3: Commit**

```bash
git add scenarios/ramp.js
git commit -m "feat: k6 ramping-vus scenario with thresholds and summary export"
```

---

## Task 6: Merge (`lib/merge.py`) — the core value

**Files:**
- Create: `lib/merge.py`
- Test: `tests/test_merge.py`

**Interfaces:**
- Consumes: `<id>_k6.csv`, `<id>_k6_summary.json`, `<id>_stats.csv` (paths as `argv[1..3]`).
- Produces: Markdown report on stdout. Internal functions (imported by the test): `percentile(values, p)`, `parse_thresholds(summary)`, `read_k6(path)`, `read_stats(path)`, `bucketize(k6_rows, stats_rows, bucket_s)`, `find_breakpoint(buckets, thresholds)`, `render(summary, buckets, breakpoint)`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_merge.py — run: python3 -m unittest tests.test_merge  (from repo root)
import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import merge  # noqa: E402


class TestMerge(unittest.TestCase):
    def test_percentile(self):
        self.assertEqual(merge.percentile([10, 20, 30, 40], 50), 30)
        self.assertEqual(merge.percentile([100], 95), 100)
        self.assertEqual(merge.percentile([], 95), None)

    def test_parse_thresholds(self):
        summary = {
            "thresholds": {
                "http_req_duration": {"p(95)<500": {"ok": True}},
                "http_req_failed": {"rate<0.01": {"ok": False}},
            }
        }
        th = merge.parse_thresholds(summary)
        self.assertAlmostEqual(th["http_req_duration"], 500.0)
        self.assertAlmostEqual(th["http_req_failed"], 0.01)

    def test_bucketize_and_breakpoint(self):
        # k6 rows: (metric_name, timestamp, value)
        k6 = [
            ("vus", 100, 10), ("http_req_duration", 100, 200), ("http_req_failed", 100, 0),
            ("vus", 100, 10), ("http_req_duration", 100, 300), ("http_req_failed", 100, 0),
            ("vus", 110, 50), ("http_req_duration", 110, 700), ("http_req_failed", 110, 1),
            ("vus", 110, 50), ("http_req_duration", 110, 800), ("http_req_failed", 110, 1),
        ]
        # stats rows: dicts with epoch, cpu_perc, mem_perc, mem_usage
        stats = [
            {"epoch": 100, "cpu_perc": 20.0, "mem_perc": 30.0, "mem_usage": "0.5GiB / 2GiB"},
            {"epoch": 110, "cpu_perc": 95.0, "mem_perc": 35.0, "mem_usage": "0.6GiB / 2GiB"},
        ]
        buckets = merge.bucketize(k6, stats, bucket_s=10)
        self.assertEqual(len(buckets), 2)
        b0, b1 = buckets
        self.assertEqual(b0["vus"], 10)
        self.assertEqual(b0["p95"], merge.percentile([200, 300], 95))
        self.assertEqual(b1["vus"], 50)
        self.assertAlmostEqual(b1["err_rate"], 1.0)
        self.assertAlmostEqual(b1["cpu"], 95.0)

        th = {"http_req_duration": 500.0, "http_req_failed": 0.01}
        bp = merge.find_breakpoint(buckets, th)
        self.assertIsNotNone(bp)
        self.assertEqual(bp["vus"], 50)

    def test_no_breakpoint(self):
        buckets = [{"t": 100, "vus": 10, "p95": 100, "err_rate": 0.0, "cpu": 10, "mem": 10, "mem_usage": "-"}]
        th = {"http_req_duration": 500.0, "http_req_failed": 0.01}
        self.assertIsNone(merge.find_breakpoint(buckets, th))

    def test_end_to_end_render(self):
        d = tempfile.mkdtemp()
        k6csv = os.path.join(d, "k6.csv")
        with open(k6csv, "w") as f:
            f.write("metric_name,timestamp,metric_value,extra_tags\n")
            f.write("vus,100,10.0,testid=ls-x\n")
            f.write("http_req_duration,100,200.0,testid=ls-x\n")
            f.write("http_req_failed,100,0.0,testid=ls-x\n")
            f.write("vus,110,50.0,testid=ls-x\n")
            f.write("http_req_duration,110,900.0,testid=ls-x\n")
            f.write("http_req_failed,110,1.0,testid=ls-x\n")
        statscsv = os.path.join(d, "stats.csv")
        with open(statscsv, "w") as f:
            f.write("epoch,testid,cpu_perc,mem_usage,mem_perc\n")
            f.write("100,ls-x,20.00%,0.5GiB / 2GiB,30.00%\n")
            f.write("110,ls-x,95.00%,0.6GiB / 2GiB,35.00%\n")
        summ = os.path.join(d, "s.json")
        with open(summ, "w") as f:
            json.dump({"testid": "ls-x", "verdict": "fail",
                       "thresholds": {"http_req_duration": {"p(95)<500": {"ok": False}},
                                      "http_req_failed": {"rate<0.01": {"ok": False}}}}, f)
        md = merge.build_report(k6csv, summ, statscsv, bucket_s=10)
        self.assertIn("ls-x", md)
        self.assertIn("Breakpoint", md)
        self.assertIn("50", md)  # breakpoint VU count appears


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests.test_merge`
Expected: FAIL (`ModuleNotFoundError: merge` / functions undefined).
(If `tests/__init__.py` is needed for the import path, the test adds `lib` to `sys.path` directly, so run from repo root.)

- [ ] **Step 3: Write `lib/merge.py`**

```python
#!/usr/bin/env python3
"""Merge k6 time-series CSV + summary JSON + docker-stats CSV into a Markdown
report. Pure stdlib (csv, json). See docs/decisions/0006 and 0007."""
import csv
import json
import re
import sys

K6_METRICS = ("http_req_duration", "http_req_failed", "vus")


def percentile(values, p):
    """Index-based percentile: s[floor(p/100 * n)], clamped. Returns None for
    empty input. percentile([10,20,30,40], 50) == 30; percentile([100], 95) == 100."""
    if not values:
        return None
    s = sorted(values)
    k = min(len(s) - 1, int((p / 100.0) * len(s)))
    return s[k]


def parse_thresholds(summary):
    """Map metric -> numeric bound extracted from its threshold source string.
    ponytail: assumes '<' thresholds (higher = worse), the norm for latency/errors."""
    out = {}
    for metric, sources in summary.get("thresholds", {}).items():
        for src in sources:
            m = re.search(r"[<>]=?\s*([0-9.]+)", src)
            if m:
                out[metric] = float(m.group(1))
                break
    return out


def read_k6(path):
    """Yield (metric_name, int(timestamp), float(value)) for the metrics we use."""
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            name = r.get("metric_name")
            if name in K6_METRICS:
                try:
                    rows.append((name, int(float(r["timestamp"])), float(r["metric_value"])))
                except (KeyError, ValueError):
                    continue
    return rows


def _num(s):
    return float(str(s).strip().rstrip("%"))


def read_stats(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            try:
                rows.append({
                    "epoch": int(r["epoch"]),
                    "cpu_perc": _num(r["cpu_perc"]),
                    "mem_perc": _num(r["mem_perc"]),
                    "mem_usage": r.get("mem_usage", "-"),
                })
            except (KeyError, ValueError):
                continue
    return rows


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def bucketize(k6_rows, stats_rows, bucket_s):
    """Group both streams into fixed time windows aligned to bucket_s.
    k6_rows: iterable of (metric, ts, value). stats_rows: list of dicts."""
    def key(ts):
        return (ts // bucket_s) * bucket_s

    windows = {}
    for metric, ts, val in k6_rows:
        w = windows.setdefault(key(ts), {"dur": [], "fail": [], "vus": []})
        if metric == "http_req_duration":
            w["dur"].append(val)
        elif metric == "http_req_failed":
            w["fail"].append(val)
        elif metric == "vus":
            w["vus"].append(val)

    stats_by = {}
    for s in stats_rows:
        stats_by.setdefault(key(s["epoch"]), {"cpu": [], "mem": [], "usage": []})
        stats_by[key(s["epoch"])]["cpu"].append(s["cpu_perc"])
        stats_by[key(s["epoch"])]["mem"].append(s["mem_perc"])
        stats_by[key(s["epoch"])]["usage"].append(s["mem_usage"])

    buckets = []
    for t in sorted(windows):
        w = windows[t]
        st = stats_by.get(t, {"cpu": [], "mem": [], "usage": []})
        vus = w["vus"]
        buckets.append({
            "t": t,
            "vus": int(round(_mean(vus))) if vus else 0,
            "p95": percentile(w["dur"], 95),
            "err_rate": _mean(w["fail"]) if w["fail"] else 0.0,
            "cpu": _mean(st["cpu"]),
            "mem": _mean(st["mem"]),
            "mem_usage": st["usage"][-1] if st["usage"] else "-",
        })
    return buckets


def find_breakpoint(buckets, thresholds):
    """First bucket that crosses a threshold (higher = worse)."""
    lat = thresholds.get("http_req_duration")
    err = thresholds.get("http_req_failed")
    for b in buckets:
        if lat is not None and b["p95"] is not None and b["p95"] > lat:
            return b
        if err is not None and b["err_rate"] is not None and b["err_rate"] > err:
            return b
    return None


def _fmt(x, suffix=""):
    return "-" if x is None else f"{x:.2f}{suffix}"


def render(summary, buckets, breakpoint, thresholds):
    lines = []
    lines.append(f"# loadscope report — {summary.get('testid', '?')}")
    lines.append("")
    lines.append(f"**Verdict:** {summary.get('verdict', '?')}")
    lines.append("")
    lines.append("**Thresholds judged against:**")
    for metric, sources in summary.get("thresholds", {}).items():
        for src, res in sources.items():
            mark = "ok" if res.get("ok") else "FAIL"
            lines.append(f"- `{metric}` {src} — {mark}")
    lines.append("")
    lines.append("| time | VUs | p95 (ms) | err rate | CPU % | MEM % | MEM used |")
    lines.append("|------|-----|----------|----------|-------|-------|----------|")
    for b in buckets:
        lines.append(
            f"| {b['t']} | {b['vus']} | {_fmt(b['p95'])} | "
            f"{_fmt(b['err_rate'])} | {_fmt(b['cpu'])} | {_fmt(b['mem'])} | {b['mem_usage']} |"
        )
    lines.append("")
    if breakpoint:
        cpu = breakpoint["cpu"] or 0
        mem = breakpoint["mem"] or 0
        bound = "CPU-bound" if cpu >= mem else "RAM-bound"
        lines.append(
            f"## Breakpoint: VUs={breakpoint['vus']} (t={breakpoint['t']})"
        )
        lines.append("")
        lines.append(
            f"First threshold breach at **{breakpoint['vus']} VUs**: "
            f"p95={_fmt(breakpoint['p95'])}ms, err={_fmt(breakpoint['err_rate'])} — "
            f"CPU {_fmt(cpu, '%')}, MEM {_fmt(mem, '%')} → **{bound}**."
        )
    else:
        last = buckets[-1]["vus"] if buckets else 0
        lines.append(f"## No breakpoint — thresholds held up to {last} VUs.")
    lines.append("")
    return "\n".join(lines)


def build_report(k6csv, summary_path, statscsv, bucket_s):
    with open(summary_path) as f:
        summary = json.load(f)
    thresholds = parse_thresholds(summary)
    buckets = bucketize(read_k6(k6csv), read_stats(statscsv), bucket_s)
    bp = find_breakpoint(buckets, thresholds)
    return render(summary, buckets, bp, thresholds)


def main(argv):
    if len(argv) < 4:
        print("usage: merge.py <k6.csv> <summary.json> <stats.csv> [bucket_s]", file=sys.stderr)
        return 2
    bucket_s = int(argv[4]) if len(argv) > 4 else 5
    print(build_report(argv[1], argv[2], argv[3], bucket_s))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests.test_merge`
Expected: `OK` (5 tests pass).
(If import fails, ensure `tests/__init__.py` exists: `touch tests/__init__.py`.)

- [ ] **Step 5: Commit**

```bash
git add lib/merge.py tests/test_merge.py tests/__init__.py
git commit -m "feat: merge k6 + docker-stats into correlated report (stdlib only)"
```

---

## Task 7: Orchestrator (`lib/run.sh`) + report command

**Files:**
- Modify: `lib/run.sh` (replace the Task 2 stub)
- Test: `tests/test_run.sh`

**Interfaces:**
- Consumes: config env vars; `SCRIPT_DIR`, `SCENARIO`, `TESTID`; `lib/preflight.sh` (`preflight_main`); `lib/merge.py`; `remote/logger.sh`.
- Produces: `run_main` (full pipeline) and `report_main` (regenerate report from existing artifacts). Testable helper: `gen_testid` (uses `TESTID_PREFIX`).

- [ ] **Step 1: Write the failing test (testid generation + report path guard)**

```bash
#!/usr/bin/env bash
# tests/test_run.sh — run: bash tests/test_run.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SCRIPT_DIR="$ROOT"; export SCRIPT_DIR
TESTID_PREFIX="tp"; export TESTID_PREFIX
# shellcheck disable=SC1091
. "$ROOT/lib/run.sh"
fail=0

id="$(gen_testid)"
echo "$id" | grep -qE '^tp-[0-9]{8}-[0-9]{6}$' || { echo "FAIL: bad testid '$id'"; fail=1; }

# report_main with no --testid must error out (not silently run)
TESTID=""; export TESTID
if report_main >/dev/null 2>&1; then echo "FAIL: report_main ran without testid"; fail=1; fi

[ "$fail" -eq 0 ] && echo "PASS test_run"
exit "$fail"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `bash tests/test_run.sh`
Expected: FAIL (`gen_testid` undefined in the stub).

- [ ] **Step 3: Write `lib/run.sh`**

```bash
#!/usr/bin/env bash
# Sourced by the dispatcher. Orchestrates a run and (re)generates reports.

gen_testid() { echo "${TESTID_PREFIX:-ls}-$(date +%Y%m%d-%H%M%S)"; }

_reports() { echo "$SCRIPT_DIR/reports"; }

_on_fail() {
  local id="$1" pid="$2"
  [ -n "$pid" ] && kill "$pid" 2>/dev/null
  local d="$SCRIPT_DIR/debug/$id"
  mkdir -p "$d"
  [ -f "$(_reports)/${id}_logger.err" ] && cp "$(_reports)/${id}_logger.err" "$d/" 2>/dev/null
  ssh -o BatchMode=yes "$SSH_TARGET" \
    "docker ps; echo '--- inspect ---'; docker inspect '$SERVICE_CONTAINER'" \
    > "$d/vps_state.txt" 2>&1 || true
  echo "run failed — debug captured in debug/$id/" >&2
}

run_main() {
  . "$SCRIPT_DIR/lib/preflight.sh"
  preflight_main

  local id; id="${TESTID:-$(gen_testid)}"
  local r; r="$(_reports)"
  mkdir -p "$r"
  local stats="$r/${id}_stats.csv"
  local k6csv="$r/${id}_k6.csv"
  local summ="$r/${id}_k6_summary.json"
  local lerr="$r/${id}_logger.err"

  local ssh_pid=""
  trap '_on_fail "$id" "$ssh_pid"' EXIT

  echo "starting remote logger (testid=$id)..."
  ssh -o BatchMode=yes "$SSH_TARGET" \
    "bash -s -- '$SERVICE_CONTAINER' '${POLL_INTERVAL_S:-1}' '$id'" \
    < "$SCRIPT_DIR/remote/logger.sh" > "$stats" 2> "$lerr" &
  ssh_pid=$!

  echo "running k6..."
  k6 run \
    -e TARGET_URL="$TARGET_URL" \
    -e MAX_VUS="${MAX_VUS:-200}" \
    -e STAGE_DURATION="${STAGE_DURATION:-30s}" \
    -e TESTID="$id" \
    -e SUMMARY_OUT="$summ" \
    --tag testid="$id" \
    --out csv="$k6csv" \
    "$SCENARIO"

  kill "$ssh_pid" 2>/dev/null || true
  wait "$ssh_pid" 2>/dev/null || true
  ssh_pid=""
  trap - EXIT

  echo "merging..."
  python3 "$SCRIPT_DIR/lib/merge.py" "$k6csv" "$summ" "$stats" "${POLL_INTERVAL_S:-1}" \
    > "$r/${id}_report.md"
  echo "report: reports/${id}_report.md"
}

report_main() {
  local id="${TESTID:-}"
  if [ -z "$id" ]; then
    echo "report requires --testid <id>" >&2
    exit 1
  fi
  local r; r="$(_reports)"
  python3 "$SCRIPT_DIR/lib/merge.py" \
    "$r/${id}_k6.csv" "$r/${id}_k6_summary.json" "$r/${id}_stats.csv" "${POLL_INTERVAL_S:-1}" \
    > "$r/${id}_report.md"
  echo "report: reports/${id}_report.md"
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `bash tests/test_run.sh`
Expected: `PASS test_run`.

- [ ] **Step 5: Shellcheck**

Run: `shellcheck lib/run.sh`
Expected: clean. (If SC2009/`docker ps` warns, it is a remote command string, not local — add `# shellcheck disable=SC2009` above that line.)

- [ ] **Step 6: Commit**

```bash
git add lib/run.sh tests/test_run.sh
git commit -m "feat: run orchestrator (stream logger, k6, merge) and report command"
```

---

## Task 8: README (prerequisites + usage)

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: nothing. Documents Tasks 1–7 for a first-time user.

- [ ] **Step 1: Write `README.md`**

````markdown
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

On failure, debug context is captured on the PC in `debug/<id>/`.

## Notes

- `docker stats` CPU% can exceed 100% (multi-core) — that's expected.
- Tested on bash 3.2+ (macOS default) and Linux.

## Running the tests

```bash
for t in tests/test_*.sh; do bash "$t"; done
python3 -m unittest tests.test_merge
```
````

- [ ] **Step 2: Verify links resolve**

Run: `ls docs/SPEC.md docs/decisions/README.md scenarios/ramp.js config/target.env.example`
Expected: all four paths listed (no "No such file").

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: README with prerequisites, usage, and configuration"
```

---

## Self-Review

**Spec coverage:**
- CLI `run`/`preflight`/`report`/`help` — Tasks 2, 4, 7. ✓
- 7 validators incl. RTT-correct skew + TARGET_URL reachability — Task 4. ✓
- Logger pushed via SSH stdin, CSV to stdout, first sample dropped, VPS epoch — Tasks 3, 7. ✓
- k6 time series (`--out csv`) + summary JSON (`handleSummary`) with thresholds/verdict — Tasks 5, 7. ✓
- merge: temporal bucket join, breakpoint + resource state, thresholds shown, stdlib only — Task 6. ✓
- No-trace + PC-side debug on failure (trap) — Task 7. ✓
- Clone-first dispatcher, portable symlink resolution — Task 2. ✓
- Config schema, gitignore — Task 1. ✓
- Prerequisites/usage docs — Task 8. ✓

**Placeholder scan:** no TBD/TODO; every code step has full code; every test has assertions. ✓

**Type/name consistency:** `gen_testid` (Task 7 test + impl); `skew_ok`/`preflight_main` (Task 4); `build_report`/`bucketize`/`find_breakpoint`/`percentile`/`parse_thresholds` names match between `merge.py` and `test_merge.py`; artifact names match Global Constraints across Tasks 6–8. ✓

**Note for the implementer:** Tasks 5 and 7's live paths (`k6 run`, SSH streaming) can only be exercised end-to-end against a real VPS + service. Their unit tests cover the logic that can be isolated (compile check, testid, skew, report guard, full merge); the SSH/k6 wiring is validated by a real `./loadscope run` once a target is configured.
