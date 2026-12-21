#!/bin/bash
# Part B chain (detached): K6 step-B rows, main replay, calm replay. Each through batch_guard (8 cores).
cd /home/ubuntu/Research/Repos/multirelay/quiclab
B=reports/paper-v1-2026-11-27/B
G="python3 reports/batch_guard.py auto --session analysis --cores 8"
$G --what "B: K6 step-B rows (66)" --expect 00:10 -- .venv/bin/python3 $B/k6stepb.py > $B/k6stepb.log 2>&1
echo "$(date) k6 stepb: $(wc -l < $B/k6-stepb.jsonl) rows, $(grep -c '"error"' $B/k6-stepb.jsonl) errors" >> $B/chain.log
$G --what "B: v3 replay (546 + K6 + B4 list)" --expect 00:40 -- .venv/bin/python3 $B/bpass.py rows --jobs 8 > $B/rows.log 2>&1
echo "$(date) rows: $(wc -l < $B/rows.jsonl) rows, $(grep -c '"error"' $B/rows.jsonl) errors" >> $B/chain.log
$G --what "B: v3 calm replay (119)" --expect 00:15 -- .venv/bin/python3 $B/bpass.py calm --jobs 8 > $B/calm.log 2>&1
echo "$(date) calm: $(wc -l < $B/calm.jsonl) rows, $(grep -c '"error"' $B/calm.jsonl) errors" >> $B/chain.log
echo "$(date) chain done" >> $B/chain.log
