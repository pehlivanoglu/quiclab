#!/bin/sh
# Step B / item 3 rows (user order 2026-11-21): 547 in-scope runs, 8 workers, peak ~20 GB, farm outside quiclab.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scoring-audit-2026-11-19
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (rows ~0.4 GB, farm peak ~1 GB outside quiclab); 8 workers, ~20 GB" >> $D/stepb.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/stepb.log; exit 3; }
python3 reports/batch_guard.py auto --session npr-k5 --what "audit step B rows (547 runs)" --cores 8 --expect "+1h" -- \
  nice -n 19 .venv/bin/python3 $D/stepb_rows.py rows --jobs 8 >> $D/stepb.log 2>> $D/guard-stepb.log
date '+%F %T' > $D/stepb.done
