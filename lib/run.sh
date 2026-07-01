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
  # shellcheck disable=SC1091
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
    return 1
  fi
  local r; r="$(_reports)"
  python3 "$SCRIPT_DIR/lib/merge.py" \
    "$r/${id}_k6.csv" "$r/${id}_k6_summary.json" "$r/${id}_stats.csv" "${POLL_INTERVAL_S:-1}" \
    > "$r/${id}_report.md"
  echo "report: reports/${id}_report.md"
}
