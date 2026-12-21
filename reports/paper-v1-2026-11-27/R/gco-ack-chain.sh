#!/usr/bin/env bash
# After the running A-F1 batch: GCC timed at ACK arrival (R/gccack.py), then the full gco evaluation with it, for the
# unconfirmed alternative and for A-F1. Each step registers with reports/batch_guard.py. Resume-safe.
#   bash gco-ack-chain.sh [JOBS]        (default 10)
set -uo pipefail
JOBS=${1:-10}
CR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
R=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/R
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
GUARD=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/batch_guard.py
LOG=$CR/gccack/chain.log
mkdir -p "$CR/gccack"
cd "$R"
echo "$(date +%T) waiting for the A-F1 batch" >> "$LOG"
until sed -n '/RESTART/,$p' "$CR/gco-AF1/gco.log" | grep -q "ALL DONE"; do sleep 60; done
echo "$(date +%T) A-F1 done; START gccack" >> "$LOG"
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 ERRW_CACHE=$CR/errw-cache
/usr/bin/python3 "$GUARD" auto --session analysis --cores "$JOBS" --what "gccack: GCC overuse spans at ACK arrival (946 runs, ~5 min)" \
  -- nice -n 10 "$PY" gccack.py --jobs "$JOBS" >> "$LOG" 2>&1 || { echo "$(date +%T) FAILED gccack" >> "$LOG"; exit 1; }
n=$(grep -vc '"error"' "$CR/gccack/spans.jsonl"); echo "$(date +%T) DONE gccack ($n runs)" >> "$LOG"
for V in "" AF1; do
  D=gco${V:+-$V}-ack
  mkdir -p "$CR/$D"
  echo "$(date +%T) START $D" >> "$LOG"
  GCO_GCC=ack GCO_VARIANT=$V /usr/bin/python3 "$GUARD" auto --session analysis --cores "$JOBS" \
    --what "$D: full evaluation with GCC at ACK arrival (det 946, build/rows 276; ~50 min, <= 20 GB)" \
    -- bash gco.sh "$JOBS" >> "$CR/$D/gco.log" 2>&1 || { echo "$(date +%T) FAILED $D" >> "$LOG"; exit 1; }
  echo "$(date +%T) DONE $D" >> "$LOG"
done
echo "$(date +%T) ALL DONE" >> "$LOG"
