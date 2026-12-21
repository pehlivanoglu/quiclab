#!/bin/sh
# Stage C delay matrix + readers as the runs arrive (user 2026-11-22 item 1; stage C runs approved in advance).
# Every 5 min: each run with sim/qdelay-ticks.npz and no sim-dm/<run>/<run>.md is processed by dm_sim.py
# (1 core, ~1-2 GB at 1000 clients; 1 h CPU limit per reader and setting). Stops after 14 h.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr/nprc
end=$(( $(date +%s) + 14*3600 ))
while [ $(date +%s) -lt $end ]; do
  for f in $(find simulation/runs/stageC-quic simulation/quic/runs -name qdelay-ticks.npz 2>/dev/null); do
    rd=$(dirname $(dirname $f)); n=$(basename $rd)
    [ -f $D/sim-dm/$n/$n.md ] && continue
    [ -f $rd/sim/events-E1-0.5.json ] || [ -f $rd/sim/events-E1-0.5.json.zst ] || continue
    free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9); [ "$free" -lt 20 ] && { echo "$(date '+%F %T') disk $free GB: skip" >> $D/watch-stagec.log; continue; }
    echo "$(date '+%F %T') start $n" >> $D/watch-stagec.log
    .venv/bin/python3 reports/batch_guard.py auto --session npr-k5 --what "delay matrix + readers stage C $n (1 core, <=2 GB)" --cores 1 --expect "+1h" -- \
      sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/dm_sim.py run $rd > $D/sim-dm/$n.log 2>&1" 2>> $D/guard-dmsim.log
    echo "$(date '+%F %T') done $n" >> $D/watch-stagec.log
  done
  sleep 300
done
