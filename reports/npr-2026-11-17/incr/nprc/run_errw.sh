#!/bin/sh
# after the evwin batch: errw rates + read + report (all data sets); after T3u r1's evwin row: errw again (resumes T3u)
cd /home/ubuntu/Research/Repos/multirelay/quiclab
N=reports/npr-2026-11-17/incr/nprc
while kill -0 1371134 2>/dev/null; do sleep 60; done
python3 reports/batch_guard.py auto --session npr-k5 --what "error-aware hard reader, b, all windows (errw.py, 4 cores, <=4 GB)" --cores 4 --expect +1h -- \
  sh -c "cd $N && nice -n 19 ../../../../.venv/bin/python3 errw.py rates --jobs 4 && nice -n 19 ../../../../.venv/bin/python3 errw.py read --jobs 4 && ../../../../.venv/bin/python3 errw_report.py > /dev/null"
date; echo first pass done
until grep -q "sim-C-C5-T3u-n1000-pfifo-r1" $N/refine/evwin/sim-rows.jsonl 2>/dev/null && ! pgrep -f run_t3u_wait.sh >/dev/null; do sleep 120; done
python3 reports/batch_guard.py auto --session npr-k5 --what "T3u r1: error-aware hard reader (2 cores, <=3 GB)" --cores 2 --expect +20m -- \
  sh -c "cd $N && nice -n 19 ../../../../.venv/bin/python3 errw.py rates --jobs 2 && nice -n 19 ../../../../.venv/bin/python3 errw.py read --jobs 2 && ../../../../.venv/bin/python3 errw_report.py > /dev/null"
date; echo T3u done
