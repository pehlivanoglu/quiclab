#!/bin/sh
# K5 contribution scoring (user order 2026-11-21 item 1): ref cells, K5 runs, the 3 K5 re-runs. Guarded, nice 19.
# 8 workers (user core budget: keep 2 free; sim declared cores + 2 if it runs), farm outside quiclab, deleted per run.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/k5-contrib-2026-11-19
export K5_FARM=/home/ubuntu/a5-farm-tmp/k5contrib
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB; 8 workers, peak memory planned <= 32 GB" >> $D/k5.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/k5.log; exit 3; }
for S in "ref" "k5 --k5 $PWD/.runs/2026-11-19_2213_v4-K5" "k5rerun --k5 $PWD/.runs/2026-11-20_2211_v4-K5-rerun"; do
  python3 reports/batch_guard.py auto --session npr-k5 --what "K5 contribution rows ($S)" --cores 8 --expect "+1h" -- \
    nice -n 19 .venv/bin/python3 $D/k5_contrib.py rows --set $S --jobs 8 >> $D/k5.log 2>> $D/guard-k5.log
done
date '+%F %T' > $D/k5.done
