#!/bin/sh
# 5a, frozen detector over the 547 in-scope v3 / K1 / K2 / K3 runs (user 2026-11-20). Guarded, nice 19.
# Farm outside quiclab (/home/ubuntu/a5-farm-tmp), deleted per run after its row is checked (a5.py).
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scope-2026-11-20
CORES=${1:-2}
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected peak < 1 GB, rows ~0.3 GB); cores $CORES" >> $D/a5.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/a5.log; exit 3; }
python3 reports/batch_guard.py auto --session npr-k5 --what "5a frozen detector, 547 in-scope runs" --cores $CORES \
  --expect "+3.5h" -- nice -n 19 .venv/bin/python3 $D/a5.py rows --scope --jobs $CORES >> $D/a5.log 2>> $D/guard-a5.log
date '+%F %T' > $D/a5.done
