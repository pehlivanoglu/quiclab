#!/usr/bin/env bash
# C (independent GCC + normalised F1; no CUSUM, no F4), detection only, trendline window W = 6 and 5 (33 ms groups,
# GCC at ACK arrival). One det pass per W scores all four C variants side by side: confirmation at the overuse start (A)
# or at any tick of the overuse (A'), x ungated / hold-gated; plus ours, B and GCC as reference rows.
# Also prepares W = 5 GCC spans (eval half; cal is done) and the W = 5 back-dated onsets needed by the later grouping.
# Resume-safe: every step skips runs already done. Grouping is NOT run here.
#   bash R/gco-cdet.sh [JOBS]     (default 16)
set -uo pipefail
J=${1:-16}
CRR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/R
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$CRR/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 GCO_VARIANT=INDEP
LOG=$CRR/gco-cdet.log
cd "$P"
step() { local tag=$1; shift
  local f m; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); m=$(free -g | awk '/Mem/{print $7}')
  [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk ${f} GB" >> $LOG; exit 4; }
  while [ "$m" -lt 12 ]; do echo "$(date +%T) WAIT mem ${m} GB" >> $LOG; sleep 120; m=$(free -g | awk '/Mem/{print $7}'); done
  echo "$(date +%T) START $tag (disk ${f} GB, mem avail ${m} GB)" >> $LOG
  nice -n 10 "$@" || { echo "$(date +%T) FAILED $tag" >> $LOG; exit 1; }
  echo "$(date +%T) DONE $tag" >> $LOG; }
mkdir -p $CRR/gccack33w5 $CRR/gco-INDEP-ack33w5 $CRR/gco-INDEP-ack33w6
# W = 6: spans and onsets exist; the old det.jsonl has no A' rows -> kept as det-preAany.jsonl, det re-run
[ -f $CRR/gco-INDEP-ack33w6/det-preAany.jsonl ] || mv $CRR/gco-INDEP-ack33w6/det.jsonl $CRR/gco-INDEP-ack33w6/det-preAany.jsonl
GCO_GCC=ack33w6 step "W6 det" $PY gco.py det --jobs $J >> $CRR/gco-INDEP-ack33w6/det.log 2>&1
step "W5 spans" $PY gccack.py --jobs $J --group-ms 33 --window 5 >> $CRR/gccack33w5/run.log 2>&1
step "W5 onsets" $PY gccack_onset.py --jobs $J --window 5 >> $CRR/gccack33w5/onset.log 2>&1
GCO_GCC=ack33w5 step "W5 det" $PY gco.py det --jobs $J >> $CRR/gco-INDEP-ack33w5/det.log 2>&1
echo "$(date +%T) ALL DONE" >> $LOG
