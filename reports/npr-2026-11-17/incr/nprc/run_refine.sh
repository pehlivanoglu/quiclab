#!/bin/sh
# Refinement reader, items A and B (user 2026-11-22): 4 cores, ~2 GB. Detached; each step resumable or cheap to redo.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
for step in "emu" "emu --churn" "alone" "sim" "sim --churn"; do
  $G --what "refinement reader: $step (4 cores, ~2 GB)" --cores 4 --expect "+30m" -- nice -n 19 .venv/bin/python3 $D/refine_eval.py $step --jobs 4 >> $D/refine.log 2>&1
  echo "$(date '+%F %T') done $step" >> $D/refine.log
done
date '+%F %T' > $D/refine.done
