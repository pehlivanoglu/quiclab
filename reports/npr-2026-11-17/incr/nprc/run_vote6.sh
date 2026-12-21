#!/bin/sh
# Extension of the run_vote5.sh watcher (user 2026-11-23: C5 main-result runs, T4 r1 expected scored ~04:15 on
# 2026-11-24): from 2026-11-24 05:05 to 14:00, every 30 min, new stage C runs -> hard readers + NPR (2 cores,
# <= ~5 GB; the simulation session needs up to ~39 GB, our total stays < 18 GB).
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
start=$(date -d "2026-11-24 05:05" +%s)
end=$(date -d "2026-11-24 14:00" +%s)
while [ $(date +%s) -lt $start ]; do sleep 300; done
while [ $(date +%s) -lt $end ]; do
  n=$(find simulation/runs -name qdelay-ticks.npz | wc -l)
  d=$(wc -l < $D/refine/vote4/sim-npr-rows.jsonl)
  if [ "$n" -gt "$d" ]; then
    $G --what "new stage C runs: hard readers + NPR (2 cores, <= 5 GB)" --cores 2 --expect "+2h" -- sh -c "nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2; nice -n 19 .venv/bin/python3 $D/vote_eval.py sim-npr --jobs 2" >> $D/vote4.log 2>&1
    .venv/bin/python3 $D/vote_report.py >> $D/vote4.log 2>&1
    echo "$(date '+%F %T') new runs processed (run_vote6)" >> $D/vote4.log
  fi
  sleep 1800
done
