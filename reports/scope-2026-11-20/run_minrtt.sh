#!/bin/sh
# Min-RTT check (user 2026-11-20): waits for 5a (a5.done) and the 3 K5 re-runs, then repro (6 runs, whole-run) and the
# causal what-if sample (54 runs, running). Guarded, nice 19, 2 cores.
cd /home/ubuntu/Research/Repos/multirelay/quiclab
D=reports/scope-2026-11-20
RR=.runs/2026-11-20_2211_v4-K5-rerun
until [ -f $D/a5.done ] && [ $(ls $RR/v4-*/v3-checks.json 2>/dev/null | wc -l) -ge 3 ]; do sleep 60; done
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
echo "$(date '+%F %T') disk free ${free} GB (expected < 1 GB: farms of these runs exist under factor/farm)" >> $D/minrtt.log
[ "$free" -lt 20 ] && { echo "under 20 GB: not started" >> $D/minrtt.log; exit 3; }
GROUPING_MINRTT=whole-run python3 reports/batch_guard.py auto --session npr-k5 --what "min-RTT repro (6 runs, whole-run)" \
  --cores 2 --expect "+15min" -- nice -n 19 env GROUPING_MINRTT=whole-run .venv/bin/python3 $D/minrtt_effect.py repro --jobs 2 \
  >> $D/minrtt.log 2>> $D/guard-minrtt.log
date '+%F %T' > $D/minrtt-repro.done
python3 reports/batch_guard.py auto --session npr-k5 --what "min-RTT causal what-if (54 runs, running)" \
  --cores 2 --expect "+1h" -- nice -n 19 env GROUPING_MINRTT=running .venv/bin/python3 $D/minrtt_effect.py causal --jobs 2 \
  >> $D/minrtt.log 2>> $D/guard-minrtt.log
date '+%F %T' > $D/minrtt.done
