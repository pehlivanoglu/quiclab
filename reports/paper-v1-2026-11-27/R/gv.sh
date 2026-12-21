#!/usr/bin/env bash
# Merge-step variants (R/gvar.py): frozen, S, M-a, M-b on the recorded sets and on the synthetic grid, then R/gvar.md.
# Cells with B = 10 000 (all four variants) run 100 events, the others 500; first / last = min(100, events / 2) events.
# Usage: gv.sh [BIGJOBS]   BIGJOBS = parallel big cells (B = 10 000, frozen / M-a / M-b, ~12 GB each); default 1.
# Lanes (in parallel): recorded sets 4 cores; grid small cells 2 cores; grid big cells BIGJOBS cores.
# Writes only under $ROOT/gvar and R/gvar.md, R/gvar-dense-B.png.
set -uo pipefail
BIGJOBS=${1:-1}
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
guard() {
  local busy; busy=$($PY ../../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; return 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; return 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"; true
}
guard || exit $?
cell() {   # kind N B: one grid cell, 22 GB address-space cap; a stopped cell leaves synth-...err
  local k=$1 n=$2 b=$3
  guard || return 0
  echo "$(date +%T) START synth $k $n $b"
  local ev=500; [ "$b" = 10000 ] && ev=100        # big cells: 100 events (user 2026-11-30)
  if ! ( ulimit -v 22000000; nice -n 10 $PY gvrun.py synth "$k" "$n" "$b" --events $ev > "$ROOT/gvar/synth-$k-$n-$b.log" 2>&1 ); then
    cp "$ROOT/gvar/synth-$k-$n-$b.log" "$ROOT/gvar/synth-$k-$n-$b.err"
    echo "$(date +%T) STOPPED synth $k $n $b (see .err)"
  else
    echo "$(date +%T) DONE synth $k $n $b"
  fi
}
export -f cell guard; export ROOT PY
SMALL=() BIG=()
for k in frozen S Ma Mb; do
  for nb in "1000 100" "1000 300" "1000 1000" "10000 100" "10000 300" "10000 1000" "10000 3000" "10000 10000" \
            "100000 100" "100000 300" "100000 1000" "100000 3000" "100000 10000"; do
    set -- $nb
    if [ "$2" = 10000 ] && [ "$k" != S ]; then BIG+=("$k $nb"); else SMALL+=("$k $nb"); fi
  done
done
(
  for k in frozen S Ma Mb; do
    guard || exit 0
    echo "$(date +%T) START recorded replay $k"; nice -n 10 $PY gvrun.py replay "$k" --jobs 4 > /dev/null && echo "$(date +%T) DONE replay $k"
    echo "$(date +%T) START recorded rows $k"; nice -n 10 $PY gvrun.py rows "$k" --jobs 4 > /dev/null && echo "$(date +%T) DONE rows $k"
  done
) &
( printf '%s\n' "${BIG[@]}" | xargs -P "$BIGJOBS" -I{} bash -c 'cell {}' ) &
( printf '%s\n' "${SMALL[@]}" | xargs -P 2 -I{} bash -c 'cell {}' ) &
wait
$PY gvreport.py > /dev/null && echo "$(date +%T) ALL DONE; du: $(du -sh $ROOT/gvar | cut -f1)"
