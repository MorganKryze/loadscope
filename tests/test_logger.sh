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
