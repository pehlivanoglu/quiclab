#!/usr/bin/env bash
# GCC trendline window sweep at 33 ms groups, GCC at ACK arrival; detection only, calibration half. One window per call
# (the three windows run side by side). Resume-safe. Usage: gco-wsweep.sh WINDOW [JOBS]
set -uo pipefail
W=$1; JOBS=${2:-6}
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 ERRW_CACHE=$CR/errw-cache
cd "$(dirname "$0")"
echo "$(date +%T) START window $W (disk $(df --output=avail -BG / | tail -1 | tr -dc 0-9) GB, mem used $(free -g | awk '/Mem/{print $3}') GB)"
nice -n 10 $PY gccack.py --jobs "$JOBS" --group-ms 33 --window $W --split cal || { echo "$(date +%T) FAILED gccack $W"; exit 1; }
mkdir -p $CR/gco-ack33w$W-cal
GCO_GCC=ack33w$W GCO_SPLIT=cal nice -n 10 $PY gco.py det --jobs "$JOBS" || { echo "$(date +%T) FAILED det $W"; exit 1; }
echo "$(date +%T) DONE window $W"
