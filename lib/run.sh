#!/usr/bin/env bash
# Sourced by the dispatcher. Orchestrates a run and (re)generates reports.

gen_testid() { echo "${TESTID_PREFIX:-ls}-$(date +%Y%m%d-%H%M%S)"; }

# Report bucket = 5x the stats poll interval (floor 5s), NOT the poll interval
# itself: docker stats --no-stream takes ~1-2s per sample and VPS clock skew can
# shift samples up to CLOCK_SKEW_MAX_S, so a 1s bucket would leave most windows
# with no resource sample. Add a REPORT_BUCKET_S config knob if this needs tuning.
report_bucket() {
  local poll="${POLL_INTERVAL_S:-1}"
  case "$poll" in
    ''|*[!0-9]*)
      echo "POLL_INTERVAL_S must be a whole number of seconds (got '$poll')" >&2
      return 1 ;;
  esac
  local b=$(( poll * 5 ))
  if [ "$b" -lt 5 ]; then b=5; fi
  echo "$b"
}

# wait_for_file <path> <tries> : poll every 0.2s until <path> is non-empty.
wait_for_file() {
  local f="$1" tries="$2" i=0
  until [ -s "$f" ]; do
    i=$((i + 1))
    if [ "$i" -gt "$tries" ]; then return 1; fi
    sleep 0.2
  done
}

run_load_ui() {
  # shellcheck disable=SC1091
  . "$SCRIPT_DIR/lib/ui.sh"
  loadscope_load_ui
}

_on_fail() {
  local id="$1" pid="$2"
  [ -n "$pid" ] && kill "$pid" 2>/dev/null
  local d="$SCRIPT_DIR/debug/$id"
  mkdir -p "$d"
  [ -f "$SCRIPT_DIR/reports/${id}_logger.err" ] && cp "$SCRIPT_DIR/reports/${id}_logger.err" "$d/" 2>/dev/null
  ssh -o BatchMode=yes "$SSH_TARGET" \
    "docker ps; echo '--- inspect ---'; docker inspect '$SERVICE_CONTAINER'" \
    > "$d/vps_state.txt" 2>&1 || true
  if command -v error >/dev/null 2>&1; then
    error "run failed; debug captured in debug/$id/" || true
  else
    echo "run failed; debug captured in debug/$id/" >&2
  fi
}

run_main() {
  run_load_ui

  # shellcheck disable=SC1091
  . "$SCRIPT_DIR/lib/preflight.sh"
  preflight_main

  local id; id="${TESTID:-$(gen_testid)}"
  local r="$SCRIPT_DIR/reports"
  mkdir -p "$r"
  local stats="$r/${id}_stats.csv"
  local k6csv="$r/${id}_k6.csv"
  local summ="$r/${id}_k6_summary.json"
  local k6log="$r/${id}_k6.log"
  local lerr="$r/${id}_logger.err"

  # Compute the bucket now so a bad POLL_INTERVAL_S fails before any load runs.
  local bucket; bucket="$(report_bucket)"

  local ssh_pid=""
  trap '_on_fail "$id" "$ssh_pid"' EXIT

  action "starting remote logger (testid=$id)"
  ssh -o BatchMode=yes "$SSH_TARGET" \
    "bash -s -- '$SERVICE_CONTAINER' '${POLL_INTERVAL_S:-1}' '$id'" \
    < "$SCRIPT_DIR/remote/logger.sh" > "$stats" 2> "$lerr" &
  ssh_pid=$!

  # Gate: k6 must not start until the logger has streamed its CSV header,
  # otherwise a dead SSH session yields a silently empty stats.csv.
  local tries=50
  if ! wait_for_file "$stats" "$tries"; then
    error "remote logger produced no output in $(( tries / 5 ))s; see reports/${id}_logger.err" || true
    exit 1
  fi

  action "running k6: ${STEPS:-5} stages x ${STAGE_DURATION:-30s} (raw output: reports/${id}_k6.log)"
  local k6_rc=0
  k6 run \
    -e TARGET_URL="$TARGET_URL" \
    -e MAX_VUS="${MAX_VUS:-200}" \
    -e STAGE_DURATION="${STAGE_DURATION:-30s}" \
    -e STEPS="${STEPS:-5}" \
    -e P95_MS="${P95_MS:-500}" \
    -e ERR_RATE="${ERR_RATE:-0.01}" \
    -e TESTID="$id" \
    -e SUMMARY_OUT="$summ" \
    --tag testid="$id" \
    --out csv="$k6csv" \
    "$SCENARIO" > "$k6log" 2>&1 || k6_rc=$?

  # k6 exits 99 when a threshold is crossed. For loadscope that IS the result we
  # want (the breakpoint), not a failure. Only a different non-zero code is a real
  # k6 error, which we let the EXIT trap capture as debug.
  if [ "$k6_rc" -ne 0 ] && [ "$k6_rc" -ne 99 ]; then
    error "k6 failed; see reports/${id}_k6.log" || true
    exit "$k6_rc"
  fi
  if [ "$k6_rc" -eq 99 ]; then
    warning "quality threshold reached; generating breakpoint report"
  else
    success "k6 completed within thresholds"
  fi

  kill "$ssh_pid" 2>/dev/null || true
  wait "$ssh_pid" 2>/dev/null || true
  ssh_pid=""
  trap - EXIT

  # The header gate only proves the logger connected; the container can still
  # die mid-run and leave a stats file with no samples. Warn instead of
  # silently rendering dash-only resource columns.
  if [ "$(wc -l < "$stats")" -le 1 ]; then
    warning "stats.csv has only its header (no resource samples); see reports/${id}_logger.err"
  fi

  action "merging"
  python3 "$SCRIPT_DIR/lib/merge.py" "$k6csv" "$summ" "$stats" "$bucket" \
    --out "$r/${id}_report.md" --kpis
  success "report: reports/${id}_report.md"
}

report_main() {
  run_load_ui

  local id="${TESTID:-}"
  if [ -z "$id" ]; then
    error "report requires --testid <id>" || true
    return 1
  fi
  local r="$SCRIPT_DIR/reports"
  local bucket; bucket="$(report_bucket)"
  python3 "$SCRIPT_DIR/lib/merge.py" \
    "$r/${id}_k6.csv" "$r/${id}_k6_summary.json" "$r/${id}_stats.csv" "$bucket" \
    --out "$r/${id}_report.md" --kpis
  success "report: reports/${id}_report.md"
}
