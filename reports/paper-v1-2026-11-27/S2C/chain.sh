#!/bin/bash
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/S2C || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
$G --cores 3 --what "S2-C ARI rows emulation (read only)" --expect "00:10 6 GB" -- python3 s2c.py rows --kind emu --jobs 3 > rows-emu.log 2>&1
$G --cores 2 --what "S2-C ARI rows simulation (read only)" --expect "00:10 10 GB" -- python3 s2c.py rows --kind sim --jobs 2 > rows-sim.log 2>&1
echo "chain done $(date)" >> chain.log
