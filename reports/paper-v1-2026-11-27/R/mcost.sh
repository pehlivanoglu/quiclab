#!/usr/bin/env bash
# Merge-step cost (R/mcost.py). Usage: mcost.sh replay [JOBS]   (Part 2)
#                                     mcost.sh synth "N B L Q E" ...  (Part 3 cells, one after the other, single core)
# Writes only under $ROOT/mcost.
set -uo pipefail
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
guard() {
  local busy; busy=$($PY ../../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; exit 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"; true
}
mode=$1; shift
if [ "$mode" = replay ]; then
  guard; echo "$(date +%T) START replay"; nice -n 10 $PY mcost.py replay --jobs "${1:-4}" && echo "$(date +%T) DONE replay"
else
  for cell in "$@"; do
    guard; echo "$(date +%T) START synth $cell"
    ( ulimit -v 22000000; nice -n 10 /usr/bin/time -f "  wall %e s, peak %M KB" $PY mcost.py synth $cell ) 2>&1 | tail -2
    echo "$(date +%T) END synth $cell"
  done
fi
echo "$(date +%T) ALL DONE"
