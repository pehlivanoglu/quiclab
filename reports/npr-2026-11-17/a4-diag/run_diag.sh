#!/bin/sh
# A.4 post-hoc diagnosis rows (user 2026-11-20): fb (L1 + L2, parts a-f) then other (part d). Guarded, nice 19, 2 cores.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/a4-diag
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected use < 1 GB: GT-Q truth in $D/*/farm, rows)" >> $D/diag.log
if [ "$free" -lt 30 ]; then echo "$(date '+%F %T') under 30 GB: not started" >> $D/diag.log; exit 3; fi
[ "$free" -lt 50 ] && echo "$(date '+%F %T') WARNING under 50 GB" >> $D/diag.log
T="OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19"
python3 reports/batch_guard.py auto --session npr-k5 --what "A.4 post-hoc diagnosis rows (L1/L2 + other main)" --cores 2 --expect "+1h" \
  -- sh -c "$T .venv/bin/python3 $D/diag.py rows --set fb --jobs 2 >> $D/diag.log 2>&1; $T .venv/bin/python3 $D/diag.py rows --set other --jobs 2 >> $D/diag.log 2>&1; date '+%F %T' > $D/rows.done" 2>> $D/guard-diag.log
