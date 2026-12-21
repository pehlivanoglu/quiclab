#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/F6 || exit 1
while [ "$(grep -c '' curve-rows.jsonl 2>/dev/null)" -lt 539 ]; do sleep 30; done
sleep 20
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 6 --what "F6 level curve scoring: 539 runs x 8 levels (read only)" --expect "00:40 10 GB" -- python3 f6curve.py score --jobs 6 > curve-score.log 2>&1
for L in n3 n4 n7 n8 n10 n12; do
  $G --cores 6 --what "F6 level curve grouping rebuild $L: 184 runs (read only)" --expect "00:25 16 GB" -- python3 f6curve.py build $L --jobs 6 > build-$L.log 2>&1
done
$G --cores 6 --what "F6 level curve grouping read: 8 levels x 184 runs (read only)" --expect "00:30 8 GB" -- python3 f6curve.py group --jobs 6 > group.log 2>&1
touch curve.done
