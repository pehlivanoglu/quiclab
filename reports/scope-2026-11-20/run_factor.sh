#!/bin/sh
# Scope part 1 (factor table) + 5b/5c per-event rows (post-hoc, user 2026-11-20). Guarded, nice 19, 2 cores.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scope-2026-11-20
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected use < 1 GB: GT-Q truth in $D/factor/farm, rows)" >> $D/factor.log
if [ "$free" -lt 20 ]; then echo "$(date '+%F %T') under 20 GB: not started" >> $D/factor.log; exit 3; fi
[ "$free" -lt 50 ] && echo "$(date '+%F %T') WARNING under 50 GB" >> $D/factor.log
T="OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19"
python3 reports/batch_guard.py auto --session npr-k5 --what "scope factor table + grouping per-event rows (291 runs; factor cells first)" --cores 2 --expect "+5h" \
  -- sh -c "$T .venv/bin/python3 $D/factor.py rows --jobs 2 >> $D/factor.log 2>&1; date '+%F %T' > $D/factor.done" 2>> $D/guard-factor.log
