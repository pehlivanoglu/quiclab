#!/bin/sh
# User 2026-11-23 steps 1-3 + 6: 95 % strict measure, c2 marks, run splits. Emulation 4 cores; simulation 2 cores
# (hard readers first, then NPR rows); ~4 GB together. Then every 30 min for 14 h: new stage C runs.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
$G --what "95 % measure + c2: emulation 77 runs (4 cores, ~2 GB)" --cores 4 --expect "+1h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py emu --jobs 4 >> $D/vote4.log 2>&1 &
( $G --what "95 % measure + c2: stage C hard readers (2 cores, ~2 GB)" --cores 2 --expect "+30m" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote4.log 2>&1
  $G --what "95 % measure + c2: stage C NPR rows (2 cores, ~2 GB)" --cores 2 --expect "+3h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim-npr --jobs 2 >> $D/vote4.log 2>&1 ) &
wait
.venv/bin/python3 $D/vote_report.py >> $D/vote4.log 2>&1
date '+%F %T' > $D/vote4.done
end=$(( $(date +%s) + 14 * 3600 ))
while [ $(date +%s) -lt $end ]; do
  sleep 1800
  n=$(find simulation/runs -name qdelay-ticks.npz | wc -l)
  d=$(wc -l < $D/refine/vote4/sim-npr-rows.jsonl)
  if [ "$n" -gt "$d" ]; then
    $G --what "new stage C runs: hard readers + NPR (2 cores)" --cores 2 --expect "+2h" -- sh -c "nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2; nice -n 19 .venv/bin/python3 $D/vote_eval.py sim-npr --jobs 2" >> $D/vote4.log 2>&1
    .venv/bin/python3 $D/vote_report.py >> $D/vote4.log 2>&1
    echo "$(date '+%F %T') new runs processed" >> $D/vote4.log
  fi
done
