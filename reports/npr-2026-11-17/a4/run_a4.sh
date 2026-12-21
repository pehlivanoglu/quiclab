#!/bin/sh
# A.4 validation (a4-rules.md): valset rows (frozen candidates, re-run folder mapping), then the report.
# Guarded (batch_guard auto, nice 19, 2 cores). Disk rule: no start under 30 GB, warn under 50 GB.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/a4
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected use ~34 GB of NPR cache in $D/valset/cache; K5 also writing)" >> $D/a4.log
if [ "$free" -lt 30 ]; then echo "$(date '+%F %T') under 30 GB: not started" >> $D/a4.log; exit 3; fi
[ "$free" -lt 50 ] && echo "$(date '+%F %T') WARNING under 50 GB" >> $D/a4.log
T="OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19"
python3 reports/batch_guard.py auto --session npr-k5 --what "A.4 validation rows (valset, frozen candidates)" --cores 2 --expect "+6h" \
  -- sh -c "$T .venv/bin/python3 $D/a4.py rows --set valset --rerun .runs/2026-11-19_2030_v4-rerun --jobs 2 >> $D/a4.log 2>&1; echo rows-exit \$? >> $D/a4.log; $T .venv/bin/python3 $D/a4.py report --set valset > $D/a4-report.log 2>&1; date '+%F %T' > $D/a4.done" 2>> $D/guard-a4.log
