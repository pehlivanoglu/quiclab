#!/bin/sh
# Delay matrix chain (detached, resumable): wait for the features, then dm-dist.md, then the readers (2 cores,
# ~0.5 GB each; resumable per run), then dm-readers.md.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
until [ -f $D/dm-feat2.done ]; do sleep 30; done
OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/dm_eval.py dist > $D/dm-dist.log 2>&1
.venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "delay matrix readers (2 cores, ~1 GB)" --cores 2 --expect "+1h" -- \
  sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/dm_eval.py readers --jobs 2 >> $D/dm-readers.log 2>&1" 2>> $D/guard-dm.log
date '+%F %T' > $D/dm-readers.done
