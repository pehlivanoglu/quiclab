#!/usr/bin/env bash
# Full evaluation, our detector against GCC overuse + our hold (R/gco.py). Usage: gco.sh [JOBS]. Resume-safe.
# Writes under analysis-cache/paper-v1-2026-11-27/gco only; reads run folders read-only.
set -uo pipefail
JOBS=${1:-6}
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=/home/ubuntu/analysis-cache/paper-v1-2026-11-27/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
step() {
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  echo "$(date +%T) START $* (disk ${free} GB, mem used $(free -g | awk '/Mem/{print $3}') GB)"
  nice -n 10 $PY gco.py "$@" --jobs "$JOBS" || { echo "$(date +%T) FAILED $*"; exit 1; }
  echo "$(date +%T) DONE $*"
}
step det      # 946 detection runs: our spans (equality check), alternative spans, scoring
step build    # 276 grouping runs: event lists from the alternative's alarms
step rows     # grouping rows, variant S
step cost     # per-component timing on 12 runs (1 job)
echo "$(date +%T) ALL DONE"
