#!/usr/bin/env bash
# Run papersim commands (one per line on stdin, as `sim.py commands` prints them), JOBS at a time.
# Skips finished runs (sim/meta.json), restarts interrupted ones, checks disk before each run
# (stop below 20 GB free, warn below 50 GB). Log: the file given as LOG (appended).
#   .venv/bin/python evaluation/baselines/flowbot-2023/sim.py commands [CASE ...] --seed N | bash evaluation/baselines/papersim/batch.sh JOBS LOG
set -u
JOBS=${1:?jobs}; LOG=${2:?log file}
mkdir -p "$(dirname "$LOG")"
one() {
  run=$(printf '%s\n' "$1" | awk '{print $7}')
  if [ -f "$run/sim/meta.json" ]; then echo "$(date +%T) skip  $(basename "$run") (done)"; return 0; fi
  free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP  $(basename "$run"): ${free} GB free < 20"; return 1; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN  ${free} GB free"
  rm -rf "$run"   # partial folder of an interrupted attempt
  mkdir -p "$(dirname "$run")"
  echo "$(date +%T) start $(basename "$run") (${free} GB free)"
  if eval "$1" > "$run.out" 2>&1; then echo "$(date +%T) done  $(basename "$run")"
  else echo "$(date +%T) FAIL  $(basename "$run") (see $run.out)"; fi
}
export -f one
xargs -d '\n' -P "$JOBS" -I{} bash -c 'one "$@"' _ {} 2>&1 | tee -a "$LOG"
