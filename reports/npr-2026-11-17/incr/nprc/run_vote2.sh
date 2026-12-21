#!/bin/sh
# Paper measures (user 2026-11-22): hard / voted / voted-pb / a / NPR-A,B,C with gscore.py on emulation (4 cores),
# simulation (2 cores) and the synthetic test (8 cores); ~8 GB together; each part resumable.
# Then every 30 min for 14 h: new stage C runs are processed as they arrive.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
for T in 7000 360; do for N in 10000 1000; do for M in alarm delay; do for R in npr-c npr-b npr-a voted hard; do
  echo $N $T $M $R; done; done; done; done > $D/refine/synth2-list.txt
$G --what "paper measures: emulation 77 runs (4 cores, ~2 GB)" --cores 4 --expect "+1h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py emu --jobs 4 >> $D/vote2.log 2>&1 &
$G --what "paper measures: stage C runs (2 cores, ~3 GB)" --cores 2 --expect "+5h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote2.log 2>&1 &
$G --what "paper measures: synthetic 40 reader runs (8 cores, <= 4 GB)" --cores 8 --expect "+4h" -- xargs -P 8 -L 1 sh $D/synth_job.sh < $D/refine/synth2-list.txt >> $D/synth2.log 2>&1 &
wait
.venv/bin/python3 $D/vote_report.py >> $D/vote2.log 2>&1
date '+%F %T' > $D/vote2.done
end=$(( $(date +%s) + 14 * 3600 ))
while [ $(date +%s) -lt $end ]; do
  sleep 1800
  n=$(find simulation/runs -name qdelay-ticks.npz | wc -l)
  d=$(wc -l < $D/refine/vote2/sim-rows.jsonl)
  if [ "$n" -gt "$d" ]; then
    $G --what "paper measures: new stage C runs (2 cores)" --cores 2 --expect "+3h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote2.log 2>&1
    .venv/bin/python3 $D/vote_report.py >> $D/vote2.log 2>&1
    echo "$(date '+%F %T') new runs processed" >> $D/vote2.log
  fi
done
