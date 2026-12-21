#!/bin/sh
# Item A chain 2 (2 cores, ~1 GB): qdelay and the hard cases with the detector's F1 as input.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
Q=reports/qdelay-2026-11-22
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
export OMP_NUM_THREADS=1
$G --what "qdelay F1 input (2 cores, ~1 GB)" --cores 2 --expect "+30m" -- sh -c "nice -n 19 .venv/bin/python3 $Q/f1/qdelay_f1.py measure --jobs 2 > $Q/f1/measure.log 2>&1"
.venv/bin/python3 $Q/f1/qdelay_f1.py report --rows rows.jsonl > $Q/f1/report.log 2>&1
$G --what "hard cases F1 input (2 cores, ~1 GB)" --cores 2 --expect "+20m" -- sh -c "nice -n 19 .venv/bin/python3 $Q/hard/f1/hard_f1.py measure --jobs 2 > $Q/hard/f1/run.log 2>&1"
.venv/bin/python3 $Q/hard/f1/hard_f1.py report > $Q/hard/f1/report.log 2>&1
date '+%F %T' > $Q/f1/f1-chain.done
