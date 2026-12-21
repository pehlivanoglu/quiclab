#!/usr/bin/env bash
# Rows with the end-of-run entry (S2C_END=1) for the k table (R/byk.py) and the hytb reading (R/hytb.py).
# Writes only under $ROOT (rows-*-end.jsonl) and R/byk.*, R/hytb.*; the existing rows files are not touched.
# Usage: endrows.sh [JOBS]   (default 6)
set -euo pipefail
JOBS=${1:-6}
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$ROOT/errw-cache S2C_END=1 PYTHONWARNINGS=ignore
cd "$P"
step() {
  local busy; busy=$($PY ../batch_guard.py busy 2>&1 | tail -1)
  if [ "$busy" != "none" ]; then echo "$(date +%T) STOP: emulation busy ($busy)"; exit 3; fi
  local free; free=$(df --output=avail -BG / | tail -1 | tr -dc 0-9)
  if [ "$free" -lt 20 ]; then echo "$(date +%T) STOP: disk ${free} GB free"; exit 4; fi
  echo "$(date +%T) START $1 (disk ${free} GB free)"; shift
  "$@"
  echo "$(date +%T) DONE"
}
step "1/4 rows emu (end entry)"        $PY S2C/s2c.py rows --kind emu --jobs "$JOBS"
step "2/4 rows alarm-time (end entry)" $PY S2F/s2f.py rows --jobs "$JOBS"
step "3/4 k table"                     $PY R/byk.py
step "4/4 hytb"                        $PY R/hytb.py
echo "$(date +%T) ALL DONE"
