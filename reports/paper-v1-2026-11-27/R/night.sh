#!/usr/bin/env bash
# Night chain (user 2026-11-30): wait until the running chain-rq.sh has ended, then levels.sh (item 7), then cost.sh
# (items 9, 10). cost.sh starts when levels.sh has ended, whatever its exit status. Each script keeps its own guards
# (emulation busy, disk) and writes only under the analysis cache and R/levels.*.
set -u
L=/home/ubuntu/analysis-cache/paper-v1-2026-11-27/logs
R=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/R
echo "$(date '+%F %T') waiting for chain-rq.sh"
while pgrep -f "R/chain-rq.sh" > /dev/null; do sleep 60; done
echo "$(date '+%F %T') chain-rq.sh ended; START levels.sh"
bash "$R/levels.sh" 6 > "$L/levels.log" 2>&1
echo "$(date '+%F %T') levels.sh ended (exit $?); START cost.sh"
bash "$R/cost.sh" > "$L/cost.log" 2>&1
echo "$(date '+%F %T') cost.sh ended (exit $?); ALL DONE"
