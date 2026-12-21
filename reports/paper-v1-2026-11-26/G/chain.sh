#!/bin/bash
# G item chain (detached): wait for calm pass2 + sensitivity, then drift rows (guarded), then all score / report steps.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
G=reports/paper-v1-2026-11-26/G
while pgrep -f "[G]/calm.py pass2" >/dev/null || pgrep -f "[G]/sens.py rows" >/dev/null; do sleep 30; done
echo "$(date) batches done" >> $G/chain.log
python3 reports/batch_guard.py auto --session analysis --what "P-G drift 546 runs" --cores 8 --expect 00:40 -- python3 $G/drift.py rows --jobs 8 >> $G/drift.log 2>&1
echo "$(date) drift done" >> $G/chain.log
(cd $G && python3 calm.py report > calm-report.log 2>&1; python3 sens.py score > sens-score.log 2>&1; python3 drift.py score > drift-score.log 2>&1)
echo "$(date) scores done" >> $G/chain.log
