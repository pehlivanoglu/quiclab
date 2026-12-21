#!/bin/sh
# Detector pass (items 4, 5 B, 6, 9 detector part; user 2026-11-21): 546 step-B runs, 12 workers, farm outside quiclab.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/detpass-2026-11-21
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (rows ~0.5 GB, farm peak ~2 GB outside quiclab); 12 workers" >> $D/detpass.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/detpass.log; exit 3; }
python3 reports/batch_guard.py auto --session npr-k5 --what "detector pass items 4/5B/6/9 (546 runs)" --cores 12 --expect "+1h" -- \
  nice -n 19 .venv/bin/python3 $D/detpass.py rows --jobs 12 >> $D/detpass.log 2>> $D/guard-detpass.log
date '+%F %T' > $D/detpass.done
