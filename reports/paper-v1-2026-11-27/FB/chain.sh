#!/bin/bash
# FlowBot chain (user 2026-11-28: run in the background, emulation + simulation, released + nearest-neighbour rows).
# Detached; every heavy step through batch_guard. Resumable: fb_batch.py skips runs already in batch.jsonl.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
echo "start $(date)"
$G --cores 10 --what "FlowBot emulation 268 runs (v9 + v1)" --expect "20 min 10 GB" -- python3 fb_batch.py run --jobs 10 --sets emu,together
echo "emu done $(date)"
$G --cores 4 --what "FlowBot simulation 100 / 300 clients (20 runs)" --expect "40 min 12 GB" -- python3 fb_batch.py run --jobs 4 --sets sim100,sim300
echo "sim100/300 done $(date)"
$G --cores 6 --what "FlowBot scoring rows (partial)" --expect "10 min 8 GB" -- python3 fb_score.py rows --jobs 6
python3 fb_score.py report
echo "partial report done $(date)"
$G --cores 2 --what "FlowBot simulation 1000 clients (14 runs, 2 at a time)" --expect "hours; <= 20 GB" -- python3 fb_batch.py run --jobs 2 --sets sim1000
echo "sim1000 done $(date)"
$G --cores 6 --what "FlowBot scoring rows (final)" --expect "15 min 10 GB" -- python3 fb_score.py rows --jobs 6
python3 fb_score.py report
echo "final report done $(date)"
touch chain.done
