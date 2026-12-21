#!/bin/bash
# note FB-2: after fb_batch_r.py ends, score 0.2 vs 0.4 (preliminary) and write fb2-radius.md. Detached, guarded.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB || exit 1
until grep -q "^done" batch-r04.log; do sleep 30; done
python3 ../../batch_guard.py auto --session analysis --cores 3 --what "FlowBot 0.2 vs 0.4 scoring rows (read only)" --expect "00:10 6 GB" -- python3 fb_score_r.py rows --jobs 3 > score-r04.log 2>&1
python3 fb_score_r.py report >> score-r04.log 2>&1
echo "fb2 done $(date)" >> score-r04.log
