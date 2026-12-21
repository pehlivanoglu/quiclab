#!/usr/bin/env bash
# Rebuild after the 2026-11-29 reboot (lost /tmp scratchpad). All intermediate outputs go to $ROOT (internal disk,
# outside /tmp and quiclab); run folders read only. Steps in order, each stops the chain on failure.
#   1. n = 6 onset event lists (D4 chain, S2B/check5.json)   -> $ROOT/s2b/build-n6.jsonl, cache-n6/
#   2. alarm-time variant event lists                         -> $ROOT/s2f/build-arr.jsonl, cache-arr/, spans/
#   3. rows, every method, ARI hook                           -> $ROOT/s2c/rows-emu.jsonl
#   4. rows of the alarm-time variant                         -> $ROOT/s2f/rows-arr.jsonl
#   5. R-GRP readings (eps rows, replay)                      -> $ROOT/rgrp/rgrp-out.json
# Usage: rebuild.sh [JOBS]   (default 6)
set -euo pipefail
JOBS=${1:-6}
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache          # tick-cache and chosen-cache land next to it, under $ROOT
cd "$P"
step() {
  local busy; busy=$($PY ../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; exit 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  [ "$free" -lt 50 ] && echo "$(date +%T) WARN: disk ${free} GB free"
  echo "$(date +%T) START $1 (disk ${free} GB free)"; shift
  "$@"
  echo "$(date +%T) DONE"
}
step "1/5 onset n6 build"   $PY S2B/s2b.py emu6 --jobs "$JOBS"
step "2/5 alarm-time build" $PY S2F/s2f.py build --jobs "$JOBS"
step "3/5 rows emu"         $PY S2C/s2c.py rows --kind emu --jobs "$JOBS"
step "4/5 rows alarm-time"  $PY S2F/s2f.py rows --jobs "$JOBS"
step "5/5 rgrp"             $PY R/rgrp.py --jobs "$JOBS"
echo "$(date +%T) ALL DONE; du: $(du -sh $ROOT | cut -f1)"
