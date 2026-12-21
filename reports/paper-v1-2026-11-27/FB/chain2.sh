#!/bin/bash
# FlowBot chain, second form (2026-11-28): replaces chain.sh after step 1 was started, so that the 1000-client step runs
# ONE run at a time (simulation session: their scoring peaks at ~30 GB; our 1000-client memory is not measured yet).
# Waits for the running step-1 batch (emulation) to end, then steps 2-5. Detached; heavy steps through batch_guard.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
echo "chain2 start $(date)"
while pgrep -f "fb_batch.py run --jobs 10 --sets emu,together" > /dev/null; do sleep 30; done
echo "emu done $(date)"
$G --cores 10 --what "FlowBot emulation leftovers (resume)" --expect "minutes" -- python3 fb_batch.py run --jobs 10 --sets emu,together
$G --cores 4 --what "FlowBot simulation 100 / 300 clients (20 runs)" --expect "40 min 12 GB" -- python3 fb_batch.py run --jobs 4 --sets sim100,sim300
echo "sim100/300 done $(date)"
$G --cores 6 --what "FlowBot scoring rows (partial)" --expect "10 min 8 GB" -- python3 fb_score.py rows --jobs 6
python3 fb_score.py report
echo "partial report done $(date)"
$G --cores 1 --what "FlowBot simulation 1000 clients (14 runs, one at a time)" --expect "hours; memory per run not measured (G < 15 GB)" -- python3 fb_batch.py run --jobs 1 --sets sim1000
echo "sim1000 done $(date)"
$G --cores 6 --what "FlowBot scoring rows (final)" --expect "15 min 10 GB" -- python3 fb_score.py rows --jobs 6
python3 fb_score.py report
echo "final report done $(date)"
touch chain.done
