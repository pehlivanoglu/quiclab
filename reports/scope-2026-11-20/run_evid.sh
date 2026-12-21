#!/bin/sh
# In-episode evidence measurement (user 2026-11-20, option A): after the factor batch pause and the factor report
# (factor-report.done), guarded, nice 19, 2 cores; then the factor batch resumes where it stopped.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scope-2026-11-20
while ! grep -q PAUSED $D/factor.log; do sleep 15; done
# factor table written here too, so the chain does not depend on the interactive session (light, before the batch)
[ -f $D/factor-report.done ] || { nice -n 19 .venv/bin/python3 $D/factor_report.py > $D/factor-report.log 2>&1; date '+%F %T' > $D/factor-report.done; }
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected use ~1 GB: ticks for 4 G1 runs in $D/evid/cache, rows)" >> $D/evid.log
if [ "$free" -lt 20 ]; then echo "$(date '+%F %T') under 20 GB: not started" >> $D/evid.log; exit 3; fi
[ "$free" -lt 50 ] && echo "$(date '+%F %T') WARNING under 50 GB" >> $D/evid.log
T="OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19"
python3 reports/batch_guard.py auto --session npr-k5 --what "in-episode evidence measurement (33 r1 runs)" --cores 2 --expect "+40min" \
  -- sh -c "$T .venv/bin/python3 $D/evid.py rows --jobs 2 >> $D/evid.log 2>&1; date '+%F %T' > $D/evid.done" 2>> $D/guard-evid.log
echo "$(date '+%F %T') resuming factor batch" >> $D/factor.log
exec $D/run_factor.sh
