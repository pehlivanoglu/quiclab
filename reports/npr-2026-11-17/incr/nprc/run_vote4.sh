#!/bin/sh
# After the gscore.smallest fix (2026-11-23): simulation restarted with fixed code (2 cores), NPR rows of the 77
# emulation runs (4 cores) and of the 16 finished 100-client runs re-computed; the synthetic xargs pass (8 cores,
# already running) is followed by a second pass that fills the NPR runs killed at the fix; then the report and
# 14 h of new stage C runs. ~8 GB together.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1 DM_INPUT=f1
$G --what "paper measures: emulation NPR rows after fix (4 cores, ~2 GB)" --cores 4 --expect "+40m" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py emu-npr --jobs 4 >> $D/vote3.log 2>&1 &
( $G --what "paper measures: 100-client NPR rows after fix (2 cores)" --cores 2 --expect "+30m" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim-npr --jobs 2 $(python3 -c "import json;print(' '.join(json.loads(x)['run'] for x in open('$D/refine/vote3/sim-rows.jsonl') if x.strip()))") >> $D/vote3.log 2>&1
  $G --what "paper measures: stage C runs, fixed code (2 cores, ~3 GB)" --cores 2 --expect "+5h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote3.log 2>&1 ) &
while pgrep -f "xargs -P 8 -L 1 sh $D/synth_job.sh" > /dev/null; do sleep 60; done
$G --what "paper measures: synthetic second pass, NPR after fix (8 cores)" --cores 8 --expect "+3h" -- xargs -P 8 -L 1 sh $D/synth_job.sh < $D/refine/synth3-list.txt >> $D/synth3.log 2>&1
wait
.venv/bin/python3 $D/vote_report.py >> $D/vote3.log 2>&1
date '+%F %T' > $D/vote3.done
end=$(( $(date +%s) + 14 * 3600 ))
while [ $(date +%s) -lt $end ]; do
  sleep 1800
  n=$(find simulation/runs -name qdelay-ticks.npz | wc -l)
  d=$(wc -l < $D/refine/vote3/sim-rows.jsonl)
  if [ "$n" -gt "$d" ]; then
    $G --what "paper measures: new stage C runs (2 cores)" --cores 2 --expect "+3h" -- nice -n 19 .venv/bin/python3 $D/vote_eval.py sim --jobs 2 >> $D/vote3.log 2>&1
    .venv/bin/python3 $D/vote_report.py >> $D/vote3.log 2>&1
    echo "$(date '+%F %T') new runs processed" >> $D/vote3.log
  fi
done
