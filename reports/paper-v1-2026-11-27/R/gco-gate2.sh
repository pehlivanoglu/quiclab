#!/usr/bin/env bash
# Hold gate (events only from alarms in which the hold engaged), calibration half of list G, A-F1, w6, 33 ms, ACK time,
# hold without z(F4), masked-tick fix. Compared with the same variant ungated (gco-AF1nF4-ack33w6-maskfix det, built
# for the calibration half of G). Stages: det held (G, cal), build held, build ungated, rows held, rows ungated.
set -uo pipefail
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 ERRW_CACHE=$CR/errw-cache GCO_GCC=ack33w6
cd "$(dirname "$0")"
step() { local f m; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); m=$(free -g | awk '/Mem/{print $7}')
         [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk $f GB"; exit 4; }; [ "$m" -lt 12 ] && { echo "$(date +%T) STOP mem avail $m GB"; exit 5; }
         echo "$(date +%T) START $* (disk $f GB, mem avail $m GB)"; "$@" || { echo "$(date +%T) FAILED $*"; exit 1; }; echo "$(date +%T) DONE $*"; }
mkdir -p $CR/gco-AF1nF4held-ack33w6-cal
export GCO_VARIANT=AF1nF4held GCO_SPLIT=cal GCO_ONLYG=1
step nice -n 10 $PY gco.py det --jobs 20
step nice -n 10 $PY gco.py build --jobs 16
unset GCO_SPLIT GCO_ONLYG
export GCO_VARIANT=AF1nF4 GCO_TAG=maskfix GCO_GFILTER=cal
step nice -n 10 $PY gco.py build --jobs 16
export GCO_VARIANT=AF1nF4held GCO_SPLIT=cal GCO_ONLYG=1; unset GCO_TAG GCO_GFILTER
step nice -n 10 $PY gco.py rows --jobs 5
export GCO_VARIANT=AF1nF4 GCO_TAG=maskfix GCO_GFILTER=cal; unset GCO_SPLIT GCO_ONLYG
step nice -n 10 $PY gco.py rows --jobs 5
echo "$(date +%T) ALL DONE"
