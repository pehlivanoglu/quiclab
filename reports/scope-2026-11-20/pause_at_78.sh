#!/bin/sh
# Pause the factor batch once the 78 factor-cell rows are written (user 2026-11-20, option A). Resume: run_factor.sh.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/scope-2026-11-20
until [ "$(grep -c . factor/rows.jsonl)" -ge 78 ]; do sleep 10; done
pkill -f "[s]cope factor table"; pkill -f "[s]h -c OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 nice -n 19 .venv/bin/python3 reports/scope-2026-11-20/factor.py"
sleep 1; pkill -f "[f]actor.py rows"; sleep 2; rm -f factor.done
echo "$(date '+%F %T') PAUSED after $(grep -c . factor/rows.jsonl) rows (option A: in-episode measurement next; resume with run_factor.sh)" >> factor.log
