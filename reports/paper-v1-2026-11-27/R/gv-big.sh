#!/usr/bin/env bash
# The big grid cells of R/gv.sh (B = 10 000, frozen / M-a / M-b, 100 events), stopped 2026-11-30 23:56 because the
# FlowBot retrain was using ~38 GB (user's decision). This script waits, then runs them one at a time and rebuilds
# R/gvar.md. Started by Claude at the user's request ("flowbot retrain bitince otomatik başlatsın").
# Waits until: the FlowBot train.py process WAIT_PID has ended, no other train.py is running, gv.sh has ended, and
# at least 20 GB of memory is available. Each cell: 22 GB address-space cap, the usual emulation and disk guards.
set -uo pipefail
WAIT_PID=${1:-1045909}
IGNORE_FB=${IGNORE_FB:-0}      # 1 = start without waiting for FlowBot (user 2026-12-01 01:12); the >= 20 GB check stays
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
avail() { awk '/MemAvailable/ {print int($2 / 1048576)}' /proc/meminfo; }
echo "$(date +%T) waiting for FlowBot pid $WAIT_PID, any train.py, gv.sh, and >= 20 GB available"
fb() { [ "$IGNORE_FB" = 1 ] && return 1; kill -0 "$WAIT_PID" 2>/dev/null || pgrep -f "flowbot/.venv-gpu/bin/python -I train.py" > /dev/null; }
while fb || pgrep -f "gv\.sh" > /dev/null || [ "$(avail)" -lt 20 ]; do
  sleep 60
done
echo "$(date +%T) start (available $(avail) GB)"
guard() {
  local busy; busy=$($PY ../../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; return 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; return 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"; true
}
for k in frozen Ma Mb; do
  for n in 10000 100000; do
    guard || exit $?
    if { [ "$IGNORE_FB" != 1 ] && pgrep -f "flowbot/.venv-gpu/bin/python -I train.py" > /dev/null; } || [ "$(avail)" -lt 20 ]; then
      echo "$(date +%T) STOP: FlowBot running again or < 20 GB available ($(avail) GB); remaining cells not run"; exit 5
    fi
    echo "$(date +%T) START synth $k $n 10000"
    if ( ulimit -v 22000000; nice -n 10 $PY gvrun.py synth "$k" "$n" 10000 --events 100 > "$ROOT/gvar/synth-$k-$n-10000.log" 2>&1 ); then
      echo "$(date +%T) DONE synth $k $n 10000"
    else
      cp "$ROOT/gvar/synth-$k-$n-10000.log" "$ROOT/gvar/synth-$k-$n-10000.err"
      echo "$(date +%T) STOPPED synth $k $n 10000 (see .err)"
    fi
  done
done
$PY gvreport.py > /dev/null && echo "$(date +%T) ALL DONE (report rebuilt)"
