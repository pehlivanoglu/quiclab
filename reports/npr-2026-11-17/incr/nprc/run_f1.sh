#!/bin/sh
# Item A (user 2026-11-22): everything of the delay matrix again with the detector's F1 as input (DM_INPUT=f1);
# outputs carry "-f1". Chain 1 (2 cores, ~1 GB): features, dist, readers, rates, full, diag.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export DM_INPUT=f1 OMP_NUM_THREADS=1
$G --what "F1 delay matrix features (2 cores, ~1 GB)" --cores 2 --expect "+20m" -- nice -n 19 .venv/bin/python3 $D/dmatrix.py features --jobs 2 >> $D/f1-chain.log 2>&1
nice -n 19 .venv/bin/python3 $D/dm_eval.py dist >> $D/f1-chain.log 2>&1
$G --what "F1 delay matrix readers (2 cores, ~1 GB)" --cores 2 --expect "+30m" -- nice -n 19 .venv/bin/python3 $D/dm_eval.py readers --jobs 2 >> $D/f1-chain.log 2>&1
nice -n 19 .venv/bin/python3 $D/dm_rates.py >> $D/f1-chain.log 2>&1
$G --what "F1 dm_full first (2 cores)" --cores 2 --expect "+15m" -- nice -n 19 .venv/bin/python3 $D/dm_full.py first --jobs 2 >> $D/f1-chain.log 2>&1
$G --what "F1 dm_diag (2 cores)" --cores 2 --expect "+15m" -- nice -n 19 .venv/bin/python3 $D/dm_diag.py run --jobs 2 >> $D/f1-chain.log 2>&1
date '+%F %T' > $D/f1-chain.done
