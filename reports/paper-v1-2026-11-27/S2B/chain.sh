#!/bin/bash
# S2-B: together n6 build, 5-run check, rows (emu then sim), FB-3 stage 1. Detached, guarded, read only on run folders.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/S2B || exit 1
G="python3 ../../batch_guard.py auto --session analysis"
until ! pgrep -f "k6sbd.py --jobs" > /dev/null; do sleep 20; done
$G --cores 2 --what "S2-B n6 event lists, 6 together runs (read only)" --expect "00:15 8 GB" -- python3 s2b.py together --jobs 2 > together.log 2>&1
$G --cores 1 --what "S2-B check: rebuild 5 D4 n6 event lists (read only)" --expect "00:10 4 GB" -- python3 s2b.py check > check.log 2>&1
$G --cores 3 --what "S2-B rows emulation + together (read only)" --expect "00:15 6 GB" -- python3 s2b.py rows --kind emu --jobs 3 > rows-emu.log 2>&1
$G --cores 2 --what "S2-B rows simulation (read only)" --expect "00:30 10 GB" -- python3 s2b.py rows --kind sim --jobs 2 > rows-sim.log 2>&1
python3 s2b.py stage1 > stage1.log 2>&1
echo "chain done $(date)" >> chain.log
