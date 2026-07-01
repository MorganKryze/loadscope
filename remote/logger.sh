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
