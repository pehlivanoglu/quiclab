#!/bin/sh
# 2026-11-23 21:10: after the running errw guard (PID 1419213): simulation part of evwin, errw, spread (all resumable);
# then, when T3u r1 is scored: the same for T3u r1 + voted reader on it.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
N=reports/npr-2026-11-17/incr/nprc
P=../../../../.venv/bin/python3
while kill -0 1419213 2>/dev/null; do sleep 60; done
python3 reports/batch_guard.py auto --session npr-k5 --what "simulation part: evwin + errw + spread (4 cores, <=6 GB)" --cores 4 --expect +1h -- \
  sh -c "cd $N && nice -n 19 $P evwin.py --jobs 4 --only sim && $P evwin_report.py > /dev/null && nice -n 19 $P errw.py rates --jobs 4 && nice -n 19 $P errw.py read --jobs 4 && $P errw_report.py > /dev/null && nice -n 19 $P spread.py --jobs 4 > /dev/null"
date; echo "pass 1 done"
R=simulation/runs/stageC-quic/quic-C5/sim-C-C5-T3u-n1000-pfifo-r1
until [ -f $R/sim/qdelay-ticks.npz ] && { [ -f $R/sim/events-E0.json ] || [ -f $R/sim/events-E0.json.zst ]; } && [ -f $R/grouping/windows.json -o -f $R/grouping/windows.json.zst ]; do sleep 120; done
sleep 600
python3 reports/batch_guard.py auto --session npr-k5 --what "T3u r1: evwin + errw + voted + spread (2 cores, <=4 GB)" --cores 2 --expect +40m -- \
  sh -c "cd $N && nice -n 19 $P evwin.py --jobs 2 --only sim && $P evwin_report.py > /dev/null && nice -n 19 $P errw.py rates --jobs 2 && nice -n 19 $P errw.py read --jobs 2 && $P errw_report.py > /dev/null && nice -n 19 $P voted_c5.py ../../../../$R > /dev/null && nice -n 19 $P spread.py --jobs 2 > /dev/null"
date; echo "T3u done"
