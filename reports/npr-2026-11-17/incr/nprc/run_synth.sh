#!/bin/sh
# Item C (user 2026-11-22): synthetic 1,000 / 10,000 clients x 360 / 7,000 events x alarm / delay x refine / NPR-A / NPR-C.
# 8 cores, <= ~8 GB; 1 h CPU per reader; resumable (a finished json is skipped).
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
export OMP_NUM_THREADS=1
for T in 7000 360; do for N in 10000 1000; do for M in alarm delay; do for R in npr-c npr-a refine; do
  echo $N $T $M $R; done; done; done; done > $D/refine/synth-list.txt
.venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "synthetic item C: 24 reader runs (8 cores, <= 8 GB)" \
  --cores 8 --expect "+4h" -- xargs -P 8 -L 1 sh $D/synth_job.sh < $D/refine/synth-list.txt >> $D/synth.log 2>&1
.venv/bin/python3 $D/synth_refine.py report >> $D/synth.log 2>&1
date '+%F %T' > $D/synth.done
