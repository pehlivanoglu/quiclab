#!/bin/sh
# Test d with the delay-matrix pools (dm_rates.py: het-rates-D1/D2/D3, and -alarm for comparison), synthetic 1000
# clients. rho 0.4: NPR-C default + fixed and frozen NPR-B / NPR-A (1 h CPU limit each); rho 0: NPR-C only.
# 3 jobs at a time, 1 core / ~0.5 GB each. Resumable: a reader whose output file reached event 700 or the limit is skipped.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/npr-2026-11-17/incr
G=".venv/bin/python3 reports/batch_guard.py auto --session npr-k5"
jobs=""
for pool in D1 D2 D3 alarm; do
  for w in npr-c npr-c-fixed npr-b npr-a; do jobs="$jobs $pool:$w:"; done
  for w in npr-c npr-c-fixed; do jobs="$jobs $pool:$w:0"; done
done
n=0
for j in $jobs; do
  pool=${j%%:*}; rest=${j#*:}; w=${rest%%:*}; rho=${rest#*:}
  rarg=""; tag=""; [ -n "$rho" ] && { rarg="--rho 0"; tag="-rho0"; }
  f=$D/synth-groups-$w$tag-het-$pool.jsonl
  if [ -f $f ] && { grep -q '"event": 700' $f || grep -q stopped_at_limit $f; }; then continue; fi
  $G --what "test d3 $w $pool $rarg" --cores 1 --expect "+1h" -- sh -c "OMP_NUM_THREADS=1 nice -n 19 .venv/bin/python3 $D/synth_groups.py run $w --pool $pool $rarg" 2>> $D/nprc/guard-d3.log &
  n=$((n+1)); [ $((n % 3)) -eq 0 ] && wait
done
wait
date '+%F %T' > $D/nprc/d3.done
