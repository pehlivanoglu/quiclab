#!/bin/sh
# c3 marks (user 2026-11-23): hard reader all data sets + window-rule wrong-mark table. 2 cores, ~2-3 GB.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
$G --what "c3 marks: hard reader, all data sets (2 cores, ~3 GB)" --cores 2 --expect "+30m" -- nice -n 19 .venv/bin/python3 $D/c3_eval.py --jobs 2 >> $D/c3.log 2>&1
$G --what "c3 marks: window-rule wrong marks (2 cores, ~3 GB)" --cores 2 --expect "+30m" -- sh -c "TRUTHW_OUT=vote5 TRUTHW_VERS=b,c-D3,c2-D3,c3-D3,c3-D1,c3-D2 nice -n 19 .venv/bin/python3 $D/truthw.py --jobs 2" >> $D/c3.log 2>&1
VOTE_OUT=vote5 .venv/bin/python3 $D/vote_report.py >> $D/c3.log 2>&1
date '+%F %T' > $D/c3.done
