#!/bin/sh
# K5 additions 6a / A rows (190 runs, 4 workers) then the gate runs (6b, 1 worker); farms outside quiclab.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/k5-contrib-2026-11-19
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (rows < 0.1 GB, farm peak ~0.5 GB outside quiclab)" >> $D/extra.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/extra.log; exit 3; }
python3 reports/batch_guard.py auto --session npr-k5 --what "K5 extra 6a/A rows (190 runs)" --cores 4 --expect "+30m" -- \
  nice -n 19 .venv/bin/python3 $D/k5_extra.py rows --jobs 4 >> $D/extra.log 2>> $D/guard-extra.log
python3 reports/batch_guard.py auto --session npr-k5 --what "K5 gate runs scoring (6b)" --cores 1 --expect "+20m" -- \
  nice -n 19 .venv/bin/python3 $D/k5_extra.py gate >> $D/extra.log 2>> $D/guard-extra.log
date '+%F %T' > $D/extra.done
