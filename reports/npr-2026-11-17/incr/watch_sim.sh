#!/bin/sh
# Item 4 (approved in advance): when the bbr1 300-client single-leaf run's sim/events-E1-0.5.json exists, run
# NPR-A, NPR-B and SETS on it (3 x 1 core, 1 h CPU limit each), then write its report. Waits at most 12 h.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr
RD=simulation/quic/runs/quic-scale-bbr1/sim-Cs-G1-sburst-n300-pfifo-r1-fast
n=0
until [ -f $RD/sim/events-E1-0.5.json ] || [ -f $RD/sim/events-E1-0.5.json.zst ]; do sleep 60; n=$((n+1)); [ $n -gt 720 ] && exit 2; done
sleep 30
echo "$(date '+%F %T') event file found" >> $D/watch-sim.log
for w in npr-a npr-b sets; do
  .venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "sim groups $w (bbr1 n300)" --cores 1 --expect "+1h" -- \
    sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/sim_groups.py run $RD $w >> $D/watch-sim.log 2>&1" 2>> $D/guard-sim.log &
done
wait
.venv/bin/python3 $D/sim_groups.py report $RD >> $D/watch-sim.log 2>&1
date '+%F %T' > $D/sim-n300.done
