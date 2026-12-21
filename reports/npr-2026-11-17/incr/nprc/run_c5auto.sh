#!/bin/sh
# 2026-11-23 (user note b, item 5): every 10 min, add newly scored C5 runs (T4 r2, T3u r2, sparse, later) to all tables:
# evwin (items 2-6), errw (truth rates), errw2 (truth-free readers), part1 tables, part2 events/spread, voted reader.
# All steps resumable; one 2-core guard per batch of new runs. Log: refine/c5auto.log
cd /home/ubuntu/Research/Repos/multirelay/quiclab
N=reports/npr-2026-11-17/incr/nprc
P=../../../../.venv/bin/python3
while pgrep -f "part2_events.py|chosen.py|cand.py|v3eval.py|v1s_eval.py|v1s_sens.py|fa_split.py" > /dev/null; do sleep 60; done   # running batches finish first
while true; do
  NEW=$(cd $N && $P c5_pending.py 2>/dev/null)
  if [ -n "$NEW" ]; then
    date; echo "new: $NEW"
    V=""; for r in $NEW; do V="$V && nice -n 19 $P voted_c5.py $r > /dev/null"; done
    python3 reports/batch_guard.py auto --session npr-k5 --what "C5 auto-add: evwin + errw + errw2 + tables + voted (2 cores, <=4 GB)" --cores 2 --expect +40m -- \
      sh -c "cd $N && nice -n 19 $P evwin.py --jobs 2 --only sim && $P evwin_report.py > /dev/null && nice -n 19 $P errw.py rates --jobs 2 && nice -n 19 $P errw.py read --jobs 2 && $P errw_report.py > /dev/null && nice -n 19 $P errw2.py --jobs 2 && $P errw2_report.py > /dev/null && $P part1.py > /dev/null && nice -n 19 $P part2_events.py --jobs 2 > /dev/null && nice -n 19 $P chosen.py build --jobs 2 && nice -n 19 $P chosen.py read --jobs 2 && $P chosen_report.py > /dev/null && nice -n 19 $P cand.py read --jobs 2 && $P cand_report.py > /dev/null && nice -n 19 $P v3eval.py --jobs 2 && $P v3eval_report.py > /dev/null && nice -n 19 $P v1s_eval.py --jobs 2 && $P v1s_report.py > /dev/null && nice -n 19 $P v1s_sens.py --jobs 2 && $P v1s_sens.py report > /dev/null && for r in $NEW; do nice -n 19 $P diag_gap.py $r > /dev/null; done $V"
    date; echo "batch done"
  fi
  sleep 600
done
