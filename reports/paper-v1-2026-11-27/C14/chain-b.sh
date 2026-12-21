#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/C14 || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 2 --what "C14-B n=6 event lists, 54 fb* runs (read only, scratchpad caches)" --expect "00:15 2 GB" -- python3 c14b.py build --jobs 2 > build-b.log 2>&1
$G --cores 2 --what "C14-B replay, 60 together runs x 2 truths (read only)" --expect "00:20 2 GB" -- python3 c14b.py rows --jobs 2 > rows-b.log 2>&1
echo "chain-b done $(date)" >> build-b.log
