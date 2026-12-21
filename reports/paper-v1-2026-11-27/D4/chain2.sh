#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/D4 || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 6 --what "D4 scoring: 621 runs x 3 levels + 5 baselines + 3x100 shifts (read only)" --expect "00:40 9 GB" -- python3 d4score.py rows --jobs 6 > score.log 2>&1
touch score.done
