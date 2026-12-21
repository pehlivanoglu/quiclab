#!/bin/bash
# D3 chain (detached): wait for pass1, then match, pass2, calm, report. Each heavy step through batch_guard.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/paper-v1-2026-11-26/D3
while pgrep -f "[D]3/d3.py pass1" >/dev/null; do sleep 30; done
echo "$(date) pass1 done: $(wc -l < $D/rows1.jsonl) rows, $(grep -c '"error"' $D/rows1.jsonl) errors" >> $D/chain.log
python3 reports/batch_guard.py auto --session analysis --what "D3 match (scoring)" --cores 1 --expect 00:15 -- python3 $D/d3.py match > $D/match.log 2>&1
echo "$(date) match done" >> $D/chain.log
python3 reports/batch_guard.py auto --session analysis --what "D3 pass2 matched levels" --cores 8 --expect 00:20 -- python3 $D/d3.py pass2 --jobs 8 > $D/pass2.log 2>&1
echo "$(date) pass2 done: $(wc -l < $D/rows2.jsonl) rows, $(grep -c '"error"' $D/rows2.jsonl) errors" >> $D/chain.log
python3 reports/batch_guard.py auto --session analysis --what "D3 calm 109 runs" --cores 8 --expect 00:15 -- python3 $D/d3.py calm --jobs 8 > $D/calm.log 2>&1
echo "$(date) calm done" >> $D/chain.log
python3 reports/batch_guard.py auto --session analysis --what "D3 report (scoring)" --cores 1 --expect 00:30 -- python3 $D/d3.py report > $D/report.log 2>&1
echo "$(date) report done" >> $D/chain.log
