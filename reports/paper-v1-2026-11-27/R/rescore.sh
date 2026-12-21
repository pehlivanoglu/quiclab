#!/usr/bin/env bash
# Layer 1 of the re-scoring with the current detector (R/rescore.py), then layer 2 at the published windows (PRE 1,
# POST 2). Usage: rescore.sh [JOBS]. Writes only under analysis-cache/paper-v1-2026-11-27/rescore and R/rescore-check-v.md.
# Every stage is resume-safe: rerunning the script continues where it stopped.
set -uo pipefail
JOBS=${1:-8}
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
CAMP_PROC='_suite\.py .*--run|run_[a-z0-9]*_campaign\.sh'
guard() {
  local busy; busy=$($PY ../../batch_guard.py busy 2>&1 | tail -1)
  # an emulation counts as running while the guard names a run AND a campaign process is alive; the guard alone can
  # name a finished campaign's last run for good (no v3-checks.json after a failed last run)
  if [ "$busy" != "none" ]; then
    if pgrep -f "$CAMP_PROC" > /dev/null; then echo "$(date +%T) STOP: emulation busy ($busy)"; exit 3; fi
    echo "$(date +%T) WARN: batch guard names $busy but no campaign process runs: taken as idle"
  fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"; true
}
step() { guard; echo "$(date +%T) START $*"; nice -n 10 $PY rescore.py "$@" --jobs "$JOBS" || { echo "$(date +%T) FAILED $*"; exit 1; }; echo "$(date +%T) DONE $*"; }
step spans          # our detector, every run of list D (+ check against fl1 V -> R/rescore-check-v.md)
step stepb          # step-B truth rows, 9 runs
step base           # detection baselines, runs without a detector-pass row
step build          # event lists of list G
step labels         # grouping-baseline window labels, G runs without labels
step fb             # FlowBot, G runs without output
step grows          # grouping rows (variant S)
step score 1 2      # layer 2 at the published windows
# coverage (user 2026-12-01): rescore.py writes error rows and goes on, so a stage can end with exit 0 and rows missing;
# this step fails when any run of the final lists lacks an error-free row in any stage -> R/rescore-cover.md
step cover
echo "$(date +%T) ALL DONE; du: $(du -sh $ROOT/rescore | cut -f1)"
