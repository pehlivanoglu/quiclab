#!/bin/sh
# c2z measurement (user 2026-11-23): waits for the running vote_eval batch (PID 1353553), then c2z_eval + fb_report vote6
cd /home/ubuntu/Research/Repos/multirelay/quiclab
while kill -0 1353553 2>/dev/null; do sleep 60; done
python3 reports/batch_guard.py auto --session npr-k5 --what "c2z marks, all data sets (2 cores, ~3 GB)" --cores 2 --expect +2h -- \
  sh -c "cd reports/npr-2026-11-17/incr/nprc && nice -n 19 ../../../../.venv/bin/python3 c2z_eval.py --jobs 2 && ../../../../.venv/bin/python3 fb_report.py vote6 > /dev/null"
date
