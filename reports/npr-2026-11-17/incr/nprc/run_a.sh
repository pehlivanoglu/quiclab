#!/bin/sh
# NPR-C test (a): synthetic 1000 clients, rho 0.4 and 0, three NPR-C variants, 1 core each (6 jobs, 3 at a time).
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
for rho in "" "--rho 0"; do
  for w in npr-c npr-c-fixed npr-c-ebh; do
    $G --what "NPR-C test a $w $rho" --cores 1 --expect "+30m" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/synth_groups.py run $w $rho" 2>> $D/nprc/guard-a.log &
  done
  wait
done
.venv/bin/python3 $D/synth_groups.py report > /dev/null 2>> $D/nprc/guard-a.log
date '+%F %T' > $D/nprc/a.done
