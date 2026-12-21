#!/bin/sh
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/detpass-2026-11-21
python3 reports/batch_guard.py auto --session npr-k5 --what "detector pass scoring (dettab)" --cores 2 --expect "+40m" -- \
  nice -n 19 .venv/bin/python3 $D/det_score.py --jobs 2 >> $D/score.log 2>> $D/guard-score.log
date '+%F %T' > $D/score.done
