#!/bin/sh
# Re-run dm_sim.py (current columns: alarm / D1 / D2 / D3, six readers, cost) on the stage C runs processed before
# 16:05 with the older report; 2 at a time, 1 core / ~0.5 GB each.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
n=0
for r in L10-n100-pfifo-r1 L10-n100-pfifo-r2 L10-n100-codel-r1 L10-n100-codel-r2 uneven-n100-pfifo-r1 L100-n100-pfifo-r1; do
  RD=simulation/runs/stageC-quic/quic-C1/sim-C-C1-$r
  .venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "dm_sim rerun $r (1 core, 0.5 GB)" --cores 1 --expect "+10m" -- \
    sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/dm_sim.py run $RD > $D/sim-dm/sim-C-C1-$r.log 2>&1" 2>> $D/guard-dmsim.log &
  n=$((n+1)); [ $((n % 2)) -eq 0 ] && wait
done
wait
date '+%F %T' > $D/rerun-sim.done
