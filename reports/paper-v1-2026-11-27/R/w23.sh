#!/usr/bin/env bash
# Slope / loss window test (R/w23.py). Arg: set (none = 10 runs, big, main); JOBS env = cores (default 2). Writes only under $ROOT/w23 and R/w23*.
set -uo pipefail
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P/R"
SET_ARG=${1:+--set $1}
[ "$($PY ../../batch_guard.py busy 2>&1 | tail -1)" != "none" ] && { echo "$(date +%T) STOP: emulation busy"; exit 3; }
f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); [ "$f" -lt 20 ] && { echo "$(date +%T) STOP: disk ${f} GB"; exit 4; }
echo "$(date +%T) spans"; nice -n 10 $PY w23.py spans --jobs ${JOBS:-2} ${SET_ARG:-} || exit 1
echo "$(date +%T) score"; nice -n 10 $PY w23.py score --jobs ${JOBS:-2} ${SET_ARG:-} || exit 1
echo "$(date +%T) report"; $PY w23.py report ${SET_ARG:-} > /dev/null && echo "$(date +%T) ALL DONE"
