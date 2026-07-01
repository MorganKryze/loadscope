#!/usr/bin/env bash
# tests/test_setup.sh — run: bash tests/test_setup.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0

tmp="$(mktemp -d)"
config="$tmp/target.env"

out="$(printf 'user@example.com\nweb\nhttp://127.0.0.1:8080\n\n' | "$ROOT/loadscope" setup --config "$config" 2>&1)"
rc=$?
if [ "$rc" -ne 0 ]; then
  echo "FAIL: setup exited $rc"
  echo "$out"
  fail=1
fi

[ -f "$config" ] || { echo "FAIL: setup did not write config"; fail=1; }

if [ -f "$config" ]; then
  # shellcheck disable=SC1090
  set -a; . "$config"; set +a
  [ "${SSH_TARGET:-}" = "user@example.com" ] || { echo "FAIL: SSH_TARGET not written"; fail=1; }
  [ "${SERVICE_CONTAINER:-}" = "web" ] || { echo "FAIL: SERVICE_CONTAINER not written"; fail=1; }
  [ "${TARGET_URL:-}" = "http://127.0.0.1:8080" ] || { echo "FAIL: TARGET_URL not written"; fail=1; }
  [ "${TESTID_PREFIX:-}" = "ls" ] || { echo "FAIL: TESTID_PREFIX default not written"; fail=1; }
  [ "${MAX_VUS:-}" = "200" ] || { echo "FAIL: MAX_VUS default not written"; fail=1; }
  [ "${STAGE_DURATION:-}" = "30s" ] || { echo "FAIL: STAGE_DURATION default not written"; fail=1; }
  [ "${CLOCK_SKEW_MAX_S:-}" = "2" ] || { echo "FAIL: CLOCK_SKEW_MAX_S default not written"; fail=1; }
  [ "${POLL_INTERVAL_S:-}" = "1" ] || { echo "FAIL: POLL_INTERVAL_S default not written"; fail=1; }
fi

echo "$out" | grep -q "config loaded" || { echo "FAIL: setup did not validate load"; fail=1; }

out="$(printf 'n\n' | "$ROOT/loadscope" setup --config "$config" 2>&1)"
rc=$?
if [ "$rc" -ne 0 ]; then
  echo "FAIL: refusing overwrite should exit 0"
  echo "$out"
  fail=1
fi
echo "$out" | grep -q "kept existing config" || { echo "FAIL: setup did not keep existing config"; fail=1; }

rm -rf "$tmp"

[ "$fail" -eq 0 ] && echo "PASS test_setup"
exit "$fail"
