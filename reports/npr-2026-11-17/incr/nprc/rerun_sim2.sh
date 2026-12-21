#!/bin/sh
# Re-run dm_sim.py on the 8 stage C runs (K up to 100, per-event cost, final groups); 2 at a time, 1 core / ~0.5 GB.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
n=0
for rd in $(find simulation/runs/stageC-quic -name qdelay-ticks.npz | xargs -n1 dirname | xargs -n1 dirname | sort); do
  r=$(basename $rd)
  .venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "dm_sim B $r (1 core, 0.5 GB)" --cores 1 --expect "+10m" -- \
    sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/dm_sim.py run $rd > $D/sim-dm/$r.log 2>&1" 2>> $D/guard-dmsim.log &
  n=$((n+1)); [ $((n % 2)) -eq 0 ] && wait
done
wait
date '+%F %T' > $D/rerun-sim2.done
