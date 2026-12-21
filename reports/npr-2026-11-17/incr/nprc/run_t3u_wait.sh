#!/bin/sh
# waits for T3u r1 scoring + the evwin batch, then evwin (resumes: T3u only), evwin_report, voted_c5 on T3u r1
cd /home/ubuntu/Research/Repos/multirelay/quiclab
R=simulation/runs/stageC-quic/quic-C5/sim-C-C5-T3u-n1000-pfifo-r1
until [ -f $R/sim/qdelay-ticks.npz ] && [ -f $R/sim/events-E0.json ] && ! pgrep -f "evwin.py --jobs" >/dev/null; do sleep 120; done
sleep 600   # scoring writes the run's files one after another; let it settle
python3 reports/batch_guard.py auto --session npr-k5 --what "T3u r1: evwin + voted reader (2 cores, <=4 GB)" --cores 2 --expect +30m -- \
  sh -c "cd reports/npr-2026-11-17/incr/nprc && nice -n 19 ../../../../.venv/bin/python3 evwin.py --jobs 2 --only sim && ../../../../.venv/bin/python3 evwin_report.py > /dev/null && nice -n 19 ../../../../.venv/bin/python3 voted_c5.py ../../../../$R > /dev/null"
date
