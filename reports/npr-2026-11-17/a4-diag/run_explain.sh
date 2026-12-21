#!/bin/sh
# NPR merge trace on L1 + L2 main runs (post-hoc, user 2026-11-20); starts after the diag rows (rows.done). Guarded.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/a4-diag
while [ ! -f $D/rows.done ]; do sleep 60; done
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected use < 0.1 GB)" >> $D/explain.log
if [ "$free" -lt 30 ]; then echo "under 30 GB: not started" >> $D/explain.log; exit 3; fi
T="OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19"
python3 reports/batch_guard.py auto --session npr-k5 --what "NPR merge trace (L1/L2 main, 21 runs)" --cores 2 --expect "+20min" \
  -- sh -c "$T .venv/bin/python3 $D/explain.py rows --jobs 2 >> $D/explain.log 2>&1; date '+%F %T' > $D/explain.done" 2>> $D/guard-explain.log
