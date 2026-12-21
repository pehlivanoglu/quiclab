#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/F6 || exit 1
while [ ! -f curve.done ]; do sleep 60; done
python3 f6curve.py table > curve-table.log 2>&1
python3 ../../batch_guard.py auto --session analysis --cores 3 --what "F6 load s065 question: 12 calm runs (read only)" --expect "00:10 4 GB" -- python3 f6load.py --jobs 3 > load.log 2>&1
python3 f6load.py table > load-table.log 2>&1
touch chain4.done
