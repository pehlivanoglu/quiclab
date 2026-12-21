#!/bin/sh
# Voted reader (user 2026-11-22 correction): emulation 4 cores + simulation 2 cores (~4 GB together); resumable.
# Then every 30 min for 14 h: new stage C runs (further 1000-client runs) are processed as they arrive.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
$G --what "voted reader: emulation 77 runs (4 cores, ~2 GB)" --cores 4 --expect "+1h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py emu --jobs 4 >> $D/vote.log 2>&1 &
$G --what "voted reader: stage C runs (2 cores, ~2 GB)" --cores 2 --expect "+2h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote.log 2>&1 &
wait
.venv/bin/python3 $D/vote_report.py >> $D/vote.log 2>&1
date '+%F %T' > $D/vote.done
end=$(( $(date +%s) + 14 * 3600 ))
while [ $(date +%s) -lt $end ]; do
  sleep 1800
  n=$(find simulation/runs -name qdelay-ticks.npz | wc -l)
  d=$(wc -l < $D/refine/vote/sim-rows.jsonl)
  if [ "$n" -gt "$d" ]; then
    $G --what "voted reader: new stage C runs (2 cores)" --cores 2 --expect "+1h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote.log 2>&1
    .venv/bin/python3 $D/vote_report.py >> $D/vote.log 2>&1
    echo "$(date '+%F %T') new runs processed" >> $D/vote.log
  fi
done
