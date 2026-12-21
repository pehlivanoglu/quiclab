#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/F6 || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 6 --what "F6 spans: n6 frozen + 7 variants, 792 runs (read only)" --expect "00:25 8 GB" -- python3 f6pass.py rows --jobs 6 > rows.log 2>&1
$G --cores 6 --what "F6 calm runs: 8 detectors, both FA rules (read only)" --expect "00:15 8 GB" -- python3 f6pass.py calm --jobs 6 > calm.log 2>&1
touch spans.done
