#!/usr/bin/env bash
# A-F1, 33 ms groups, window 6, hold without z(F4), GCC at ACK arrival: all runs (calibration + evaluation half).
# Stages: GCC spans for the evaluation half, det (946), build (276), rows (276). Resume-safe.
set -uo pipefail
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 ERRW_CACHE=$CR/errw-cache GCO_VARIANT=AF1nF4 GCO_GCC=ack33w6
cd "$(dirname "$0")"
step() { local f m; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); m=$(free -g | awk '/Mem/{print $7}')
         [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk $f GB"; exit 4; }; [ "$m" -lt 12 ] && { echo "$(date +%T) STOP mem avail $m GB"; exit 5; }
         echo "$(date +%T) START $* (disk $f GB, mem avail $m GB)"; "$@" || { echo "$(date +%T) FAILED $*"; exit 1; }; echo "$(date +%T) DONE $*"; }
mkdir -p $CR/gco-AF1nF4-ack33w6
step nice -n 10 $PY gccack.py --jobs 14 --group-ms 33 --window 6 --split eval
step nice -n 10 $PY gco.py det --jobs 14
step nice -n 10 $PY gco.py build --jobs 8
step nice -n 10 $PY gco.py rows --jobs 4
echo "$(date +%T) ALL DONE"
