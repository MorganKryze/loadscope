#!/usr/bin/env bash
# tests/test_logger.sh — run: bash tests/test_logger.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0
tmp="$(mktemp -d)"

# fake `docker`: output varies per invocation via a counter file, so the test
# can prove the first sample is dropped (call 1 => "10.00%", call 2 => "20.00%").
cat > "$tmp/docker" <<EOF
#!/usr/bin/env bash
c="\$(cat "$tmp/n" 2>/dev/null || echo 0)"
c=\$((c + 1)); echo "\$c" > "$tmp/n"
echo "\${c}0.00%,12.3MiB / 1.944GiB,0.62%"
EOF
chmod +x "$tmp/docker"

PATH="$tmp:$PATH" bash "$ROOT/remote/logger.sh" mycontainer 1 ls-test > "$tmp/out.csv" &
lpid=$!
sleep 3
kill "$lpid" 2>/dev/null; wait "$lpid" 2>/dev/null

head -1 "$tmp/out.csv" | grep -qx "epoch,testid,cpu_perc,mem_usage,mem_perc" || { echo "FAIL: bad header"; fail=1; }
# first sample (10.00%) MUST be dropped -> must not appear as a cpu field
if grep -q ',10.00%,' "$tmp/out.csv"; then echo "FAIL: first sample not dropped"; fail=1; fi
# second sample (20.00%) IS emitted, with the testid
data="$(tail -n +2 "$tmp/out.csv" | head -1)"
echo "$data" | grep -q ',ls-test,20.00%,' || { echo "FAIL: bad first data row: $data"; fail=1; }
echo "$data" | grep -qE '^[0-9]{10},' || { echo "FAIL: no epoch: $data"; fail=1; }

rm -rf "$tmp"
[ "$fail" -eq 0 ] && echo "PASS test_logger"
exit "$fail"
