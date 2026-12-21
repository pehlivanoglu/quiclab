#!/bin/sh
# Test d again with the matrix-2 / combined-state pool (het2.py): NPR-C variants, then frozen NPR-B / NPR-A / SETS
# (1 h CPU limit each), rho 0.4 and 0.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
for rho in "" "--rho 0"; do
  for w in npr-c npr-c-fixed npr-c-ebh; do
    $G --what "test d2 $w $rho" --cores 1 --expect "+20m" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/synth_groups.py run $w --pool m2-comb $rho" 2>> $D/nprc/guard-d2.log &
  done
  wait
done
for rho in "" "--rho 0"; do
  for w in npr-b npr-a sets; do
    $G --what "test d2 frozen $w $rho" --cores 1 --expect "+1h" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/synth_groups.py run $w --pool m2-comb $rho" 2>> $D/nprc/guard-d2.log &
  done
  wait
done
date '+%F %T' > $D/nprc/d2.done
