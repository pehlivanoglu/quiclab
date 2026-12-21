#!/bin/bash
# when the FlowBot chain ends: re-read the simulation rows (S2-B and S2-C) so that the 1000-client FlowBot rows use every run.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/S2C || exit 1
until [ -f ../FB/chain.done ]; do sleep 60; done
G="python3 ../../batch_guard.py auto --session analysis"
(cd ../S2B && $G --cores 2 --what "S2-B rows simulation after FlowBot chain (read only)" --expect "00:05 10 GB" -- python3 s2b.py rows --kind sim --jobs 2 > rows-sim2.log 2>&1 && python3 s2breport.py > report2.log 2>&1)
$G --cores 2 --what "S2-C ARI rows simulation after FlowBot chain (read only)" --expect "00:05 10 GB" -- python3 s2c.py rows --kind sim --jobs 2 > rows-sim2.log 2>&1
python3 s2creport.py > report2.log 2>&1
echo "after-fb done $(date)" >> chain.log
