#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/D4 || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 6 --what "D4v3 scoring: 621 runs, corrected GT-L, 3 levels + 5 baselines + 3x100 shifts (read only)" --expect "00:50 10 GB" -- python3 d4score3.py rows --jobs 6 > score3.log 2>&1
$G --cores 6 --what "D4v3 Part 4 scoring: 30 frame-rate runs fixed ticks (read only)" --expect "00:05 6 GB" -- python3 d4score3.py tick --jobs 6 > score3-tick.log 2>&1
touch score3.done
