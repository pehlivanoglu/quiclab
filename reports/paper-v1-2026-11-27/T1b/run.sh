#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/T1b || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 4 --what "T1b rows: 546 runs x 6 detectors + 100 shifts (read only)" --expect "15 min 4 GB" -- python3 t1b.py rows --jobs 4 > rows.log 2>&1
$G --cores 4 --what "T1b calm label time (92 emulation calm runs)" --expect "2 min 2 GB" -- python3 t1b.py calm --jobs 4 > calm.log 2>&1
touch done.flag
