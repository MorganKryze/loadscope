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

# exact boundaries (catch -ge/-le vs -gt/-lt off-by-one)
if skew_ok 1000 998 1002 2; then :; else echo "FAIL: exact lower edge rejected"; fail=1; fi
if skew_ok 1000 997 1002 2; then echo "FAIL: below lower edge accepted"; fail=1; fi
if skew_ok 1000 1004 1002 2; then :; else echo "FAIL: exact upper edge rejected"; fail=1; fi
if skew_ok 1000 1005 1002 2; then echo "FAIL: above upper edge accepted"; fail=1; fi

[ "$fail" -eq 0 ] && echo "PASS test_preflight"
exit "$fail"
