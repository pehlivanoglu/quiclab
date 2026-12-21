#!/usr/bin/env bash
# Items 9 and 10 (cost). Single core each, one after the other; writes only under $ROOT/cost.
# Grouping runs are capped at 24 GB of address space (ulimit -v) and 3 h each; every event is logged as it ends.
set -uo pipefail
ROOT=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$P"
busy() { [ "$($PY ../batch_guard.py busy 2>&1 | tail -1)" != "none" ]; }
lowdisk() { local f; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); [ "$f" -lt 50 ] && echo "$(date +%T) WARN: disk ${f} GB free"; [ "$f" -lt 20 ]; }
for args in "1000 T4" "1000 L100" "10000 T4" "10000 L100"; do
  busy && { echo "$(date +%T) STOP: emulation busy"; exit 3; }
  lowdisk && { echo "$(date +%T) STOP: disk below 20 GB"; exit 4; }
  echo "$(date +%T) START grouping $args"
  ( ulimit -v 24000000; timeout 3h $PY R/cost.py grouping $args --events 200 > /dev/null ) && echo "$(date +%T) DONE" || echo "$(date +%T) STOPPED (cap or error), events so far kept"
done
# run folders by the lookup rule (quiclab first, then the same path on /mnt/sbddisk); read only
S=simulation/runs/stageC-quic
for run in /home/ubuntu/Research/Repos/multirelay/quiclab/$S/quic-C1/sim-C-C1-L100-n100-pfifo-r1 \
           /mnt/sbddisk/quiclab/$S/quic-C2/sim-C-C2-L100-n300-pfifo-r1 \
           /home/ubuntu/Research/Repos/multirelay/quiclab/$S/quic-C3/sim-C-C3-L100-n1000-pfifo-r1; do
  busy && { echo "$(date +%T) STOP: emulation busy"; exit 3; }
  lowdisk && { echo "$(date +%T) STOP: disk below 20 GB"; exit 4; }
  echo "$(date +%T) START baselines $run"
  timeout 3h $PY R/cost.py baselines $run --seconds 60 --dcw-seconds 15 && echo "$(date +%T) DONE" || echo "$(date +%T) FAILED"
  rm -rf "$ROOT/cost/mirror/$(basename $run)"      # decompressed copy (outside quiclab)
done
echo "$(date +%T) ALL DONE"
