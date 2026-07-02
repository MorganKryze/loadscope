#!/usr/bin/env bash
# tests/test_dispatcher.sh — run: bash tests/test_dispatcher.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0

# help works and mentions the subcommands
out="$("$ROOT/loadscope" help 2>&1)"
echo "$out" | grep -q "setup" || { echo "FAIL: help missing 'setup'"; fail=1; }
echo "$out" | grep -q "run" || { echo "FAIL: help missing 'run'"; fail=1; }
echo "$out" | grep -q "preflight" || { echo "FAIL: help missing 'preflight'"; fail=1; }

# unknown command exits non-zero
if "$ROOT/loadscope" bogus >/dev/null 2>&1; then echo "FAIL: bogus cmd exited 0"; fail=1; fi

# symlink resolution: invoking via a symlink still finds repo files
tmp="$(mktemp -d)"; ln -s "$ROOT/loadscope" "$tmp/ls-link"
out="$("$tmp/ls-link" help 2>&1)"
echo "$out" | grep -q "run" || { echo "FAIL: symlink invocation broke"; fail=1; }
rm -rf "$tmp"

# option with a missing value fails with a clean message (not unbound $2)
out="$("$ROOT/loadscope" run -c 2>&1)" && { echo "FAIL: 'run -c' exited 0"; fail=1; }
echo "$out" | grep -q "missing value" || { echo "FAIL: no 'missing value' message, got: $out"; fail=1; }

[ "$fail" -eq 0 ] && echo "PASS test_dispatcher"
exit "$fail"
