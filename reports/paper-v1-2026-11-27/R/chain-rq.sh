#!/usr/bin/env bash
# Open items (Main(fork) task 'open items for the paper'): four read-only steps, outputs only under $O; each step stops the
# chain on failure, on a busy emulation or below 20 GB free disk. The user starts it.
#   1. rq3 replay: matched U / s cells + hytb + join (items 4, 6c, 8)            4 cores, ~2 GB
#   2. F6-SIG part B (starts before the first sender loss), redirected output   4 cores, ~1 GB   (item 3)
#   3. rq4 loss: random-loss runs, per-ACK OWD around losses                    3 cores, ~1 GB   (item 7)
#   4. rq4 cost: detector update cost, 100 / 300 / 1000 flows, ONE core, alone   1 core,  ~3 GB   (item 10)
#   5. reports (seconds)
set -euo pipefail
O=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
G="$PY ../batch_guard.py auto --session analysis"
export PYTHONWARNINGS=ignore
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
step "1/5 rq3 replay" $G --cores 4 --what "rq3 replay: matched U/s + hytb + join, 240 runs (read only)" --expect "00:30 2 GB" -- $PY R/rq3.py replay --out $O --jobs 4
step "2/5 F6-SIG loss" $G --cores 4 --what "F6-SIG part B into analysis-cache, 539 runs (read only)" --expect "00:05 1 GB" -- \
  $PY -c "import sys,runpy; from pathlib import Path; sys.path[:0]=['D4','F6']; import d4report as O; O.SCR=Path('$O/d4'); sys.argv=['f6sig.py','loss','--jobs','4']; runpy.run_path('F6/f6sig.py', run_name='__main__')"
step "3/5 rq4 loss" $G --cores 3 --what "rq4 random-loss per-ACK OWD, 9 runs (read only)" --expect "00:05 1 GB" -- $PY R/rq4.py loss --out $O --jobs 3
step "4/5 rq4 cost" $G --cores 1 --what "rq4 detector update cost, 100/300/1000 flows, single core (read only)" --expect "00:20 3 GB" -- $PY R/rq4.py cost --out $O --n 100 300 1000
step "5/5 reports" bash -c "$PY R/rq3.py report --out $O > $O/logs/rq3-report.log 2>&1 && $PY R/rq4.py report --out $O > $O/logs/rq4-report.log 2>&1"
echo "$(date +%T) ALL DONE"
