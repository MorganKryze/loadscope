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
