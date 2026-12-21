#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/D4 || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 8 --what "D4 spans n5/n6: 612 runs (read only)" --expect "00:20 8 GB" -- python3 d4pass.py rows --jobs 8 > rows.log 2>&1
$G --cores 8 --what "D4 spans n5/n6: 119 calm runs (read only)" --expect "00:05 6 GB" -- python3 d4pass.py calm --jobs 8 > calm.log 2>&1
touch spans.done
$G --cores 6 --what "D4 grouping rebuild n5: 208 runs (read only)" --expect "00:30 16 GB" -- python3 d4build.py n5 --jobs 6 > build-n5.log 2>&1
$G --cores 6 --what "D4 grouping rebuild n6: 208 runs (read only)" --expect "00:30 16 GB" -- python3 d4build.py n6 --jobs 6 > build-n6.log 2>&1
touch chain1.done
