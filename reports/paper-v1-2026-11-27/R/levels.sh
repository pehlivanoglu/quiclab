#!/usr/bin/env bash
# Item 7: grouping against the detector level. Event lists and rows at n = 3 4 5 7 8 10 12 (n = 6 exists), then the
# report. Writes only under $ROOT/levels and R/levels.{md,csv}. Usage: levels.sh [JOBS] [LEVELS...]
set -euo pipefail
JOBS=${1:-6}; shift || true
LEVELS=${*:-3 4 5 7 8 10 12}
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache PYTHONWARNINGS=ignore
cd "$P"
guard() {
  local busy; busy=$($PY ../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; exit 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"; true
}
for n in $LEVELS; do
  guard; echo "$(date +%T) START build n=$n"; $PY R/levels.py build "$n" --jobs "$JOBS"; echo "$(date +%T) DONE build n=$n"
  guard; echo "$(date +%T) START rows n=$n";  $PY R/levels.py rows "$n" --jobs "$JOBS";  echo "$(date +%T) DONE rows n=$n"
done
$PY R/levels.py report
echo "$(date +%T) ALL DONE; du: $(du -sh $ROOT/levels | cut -f1)"
