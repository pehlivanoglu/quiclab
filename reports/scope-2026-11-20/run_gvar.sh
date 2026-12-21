#!/bin/sh
# gvar.py MODE JOBS: grouping on variant onsets (item 9 sym-cap / item 10 F); farms outside quiclab.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scope-2026-11-20
M=$1; J=$2
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') $M: disk free ${free} GB (rows ~1 GB, farm peak ~2 GB outside quiclab); $J workers" >> $D/gvar-$M.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/gvar-$M.log; exit 3; }
python3 reports/batch_guard.py auto --session npr-k5 --what "gvar $M (grouping on variant onsets)" --cores $J --expect "+2h" -- \
  nice -n 19 .venv/bin/python3 $D/gvar.py $M --jobs $J >> $D/gvar-$M.log 2>> $D/guard-gvar-$M.log
date '+%F %T' > $D/gvar-$M.done
