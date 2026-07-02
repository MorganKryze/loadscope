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

# report_bucket: 5x poll interval, floor 5, default poll 1
POLL_INTERVAL_S=1; export POLL_INTERVAL_S
[ "$(report_bucket)" = "5" ] || { echo "FAIL: bucket floor (got $(report_bucket))"; fail=1; }
POLL_INTERVAL_S=3
[ "$(report_bucket)" = "15" ] || { echo "FAIL: bucket 5x (got $(report_bucket))"; fail=1; }
unset POLL_INTERVAL_S
[ "$(report_bucket)" = "5" ] || { echo "FAIL: bucket default (got $(report_bucket))"; fail=1; }

# wait_for_file: returns 0 on a non-empty file, 1 on timeout
tmp="$(mktemp -d)"
echo hi > "$tmp/ready"
wait_for_file "$tmp/ready" 1 || { echo "FAIL: wait_for_file on ready file"; fail=1; }
if wait_for_file "$tmp/never" 2; then echo "FAIL: wait_for_file did not time out"; fail=1; fi
rm -rf "$tmp"

# report_bucket: non-numeric POLL_INTERVAL_S fails with a clear message
POLL_INTERVAL_S="1s"; export POLL_INTERVAL_S
if out="$(report_bucket 2>&1)"; then echo "FAIL: report_bucket accepted '1s'"; fail=1; fi
echo "$out" | grep -q "whole number" || { echo "FAIL: no clear message for non-numeric poll, got: $out"; fail=1; }
unset POLL_INTERVAL_S

# wait_for_file: a file appearing mid-poll is caught (25 tries = 5s budget vs 0.4s write)
tmp2="$(mktemp -d)"
( sleep 0.4; echo hi > "$tmp2/late" ) &
wait_for_file "$tmp2/late" 25 || { echo "FAIL: wait_for_file missed a late file"; fail=1; }
wait
rm -rf "$tmp2"

[ "$fail" -eq 0 ] && echo "PASS test_run"
exit "$fail"
