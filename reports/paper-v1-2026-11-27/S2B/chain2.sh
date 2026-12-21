#!/bin/bash
# after chain.sh and sbdfix: re-read emulation rows with the corrected SBD labels, then the report.
cd /home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/S2B || exit 1
until grep -q "chain done" chain.log 2>/dev/null && ! pgrep -f "sbdfix.py --jobs" > /dev/null; do sleep 30; done
python3 ../../batch_guard.py auto --session analysis --cores 3 --what "S2-B rows emulation with corrected SBD (read only)" --expect "00:15 6 GB" -- python3 s2b.py rows --kind emu --jobs 3 > rows-emu2.log 2>&1
python3 s2breport.py > report.log 2>&1
echo "chain2 done $(date)" >> chain.log
