#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/F6 || exit 1
python3 ../../batch_guard.py auto --session analysis --cores 6 --what "F6 paper scoring: 792 runs, 11 detectors + 100 shifts (read only)" --expect "01:00 10 GB" -- python3 paper_score.py rows --jobs 6 > score.log 2>&1
touch score.done
