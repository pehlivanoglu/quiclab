#!/bin/sh
# Over-splitting item 1 (user 2026-11-22): NPR-B, NPR-A, SETS on the synthetic input to event 700, 3 cores in parallel.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr
T="OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19"
for w in npr-b npr-a sets; do
  .venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "synthetic groups $w to event 700" --cores 1 --expect "+2h" -- \
    sh -c "$T .venv/bin/python3 $D/synth_groups.py run $w > $D/synth-groups-$w.log 2>&1" 2>> $D/guard-synth.log &
done
wait
date '+%F %T' > $D/synth-groups.done
