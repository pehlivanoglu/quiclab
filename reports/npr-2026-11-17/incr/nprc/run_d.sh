#!/bin/sh
# NPR-C test (d): synthetic 1000 clients with per-client testbed rates, rho 0.4 and 0; NPR-C (3 variants) and frozen
# NPR-B / NPR-A / SETS, 1 core each, 1 h CPU limit per reader; 3 jobs at a time.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
for rho in "" "--rho 0"; do
  for w in npr-c npr-c-fixed npr-c-ebh; do
    $G --what "NPR-C test d $w $rho" --cores 1 --expect "+30m" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/synth_groups.py run $w --het $rho" 2>> $D/nprc/guard-d.log &
  done
  wait
  for w in npr-b npr-a sets; do
    $G --what "test d frozen $w $rho" --cores 1 --expect "+1h" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/synth_groups.py run $w --het $rho" 2>> $D/nprc/guard-d.log &
  done
  wait
done
.venv/bin/python3 $D/synth_groups.py report > /dev/null 2>> $D/nprc/guard-d.log
date '+%F %T' > $D/nprc/d.done
