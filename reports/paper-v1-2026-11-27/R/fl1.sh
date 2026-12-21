#!/usr/bin/env bash
# Round sigma floors test (R/fl1.py): detection on the main list (539 runs), grouping on the grouping list (184 runs)
# for R and V, then the report. Usage: fl1.sh [JOBS]. Writes only under $ROOT/fl1 and R/fl1*.
set -uo pipefail
JOBS=${1:-8}
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
guard() {
  local busy; busy=$($PY ../../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; exit 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"; true
}
while pgrep -f "w23.py" > /dev/null; do sleep 30; done      # the w23 main pass first (its cores)
step() { guard; echo "$(date +%T) START $*"; nice -n 10 $PY fl1.py "$@" --jobs "$JOBS" || { echo "$(date +%T) FAILED $*"; exit 1; }; echo "$(date +%T) DONE $*"; }
step spans
step score
step build R
step rows R
step build V
step rows V
$PY fl1.py report > /dev/null && echo "$(date +%T) ALL DONE; du: $(du -sh $ROOT/fl1 | cut -f1)"
