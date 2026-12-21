#!/usr/bin/env bash
# Detection only: GCC timed at ACK arrival with 5 ms (libwebrtc) and 33 ms (one frame) send-time groups, then the gco
# det stage for each (ours, GCC + our hold unconfirmed, A-F1 side row, plain GCC). Resume-safe. Usage: gco-det33.sh [JOBS]
set -uo pipefail
JOBS=${1:-6}
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 ERRW_CACHE=$CR/errw-cache
cd "$(dirname "$0")"
step() { local f; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk $f GB"; exit 4; }
         echo "$(date +%T) START $* (disk $f GB, mem used $(free -g | awk '/Mem/{print $3}') GB)"; "$@" || { echo "$(date +%T) FAILED $*"; exit 1; }; echo "$(date +%T) DONE $*"; }
step nice -n 10 $PY gccack.py --jobs "$JOBS"
step nice -n 10 $PY gccack.py --jobs "$JOBS" --group-ms 33
mkdir -p $CR/gco-ack $CR/gco-ack33
GCO_GCC=ack33 step nice -n 10 $PY gco.py det --jobs "$JOBS"
GCO_GCC=ack step nice -n 10 $PY gco.py det --jobs "$JOBS"
echo "$(date +%T) ALL DONE"
