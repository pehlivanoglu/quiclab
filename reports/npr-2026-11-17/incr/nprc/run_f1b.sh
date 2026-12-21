#!/bin/sh
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
export DM_INPUT=f1 OMP_NUM_THREADS=1
.venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "F1 delay matrix readers (2 cores, ~1 GB)" --cores 2 --expect "+30m" -- nice -n 19 .venv/bin/python3 $D/dm_eval.py readers --jobs 2 >> $D/f1-chain2.log 2>&1
.venv/bin/python3 $D/dm_full.py report >> $D/f1-chain2.log 2>&1
.venv/bin/python3 $D/dm_diag.py report >> $D/f1-chain2.log 2>&1
date '+%F %T' > $D/f1-chain.done
