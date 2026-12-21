#!/usr/bin/env bash
# Hold gate only: build and rows for the hold-gated variant (calm half of list G). det is already done. Resume-safe.
set -uo pipefail
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 ERRW_CACHE=$CR/errw-cache GCO_GCC=ack33w6 GCO_VARIANT=AF1nF4held GCO_SPLIT=cal GCO_ONLYG=1
cd "$(dirname "$0")"
step() { local f m; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); m=$(free -g | awk '/Mem/{print $7}')
         [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk $f GB"; exit 4; }; [ "$m" -lt 12 ] && { echo "$(date +%T) STOP mem avail $m GB"; exit 5; }
         echo "$(date +%T) START $* (disk $f GB, mem avail $m GB)"; "$@" || { echo "$(date +%T) FAILED $*"; exit 1; }; echo "$(date +%T) DONE $*"; }
step nice -n 10 $PY gco.py build --jobs 16
step nice -n 10 $PY gco.py rows --jobs 5
echo "$(date +%T) ALL DONE"
