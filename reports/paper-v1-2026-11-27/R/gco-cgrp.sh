#!/usr/bin/env bash
# Grouping for C, confirmation at the overuse start (A), hold-gated, W = 6: onset at the alarm start (bd0) and back-dated
# onset (bd1); event gap G 0.5 s / cap 1.5 s (frozen). Single-pass build (gco.py buildm), then rows per configuration.
# Resume-safe.   bash R/gco-cgrp.sh [BUILD_JOBS] [ROWS_JOBS]   (default 16, 5)
set -uo pipefail
J=${1:-16}; RJ=${2:-5}
CRR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
W=$CRR/gco-INDEP-ack33w6
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/R
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$CRR/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 GCO_VARIANT=INDEP GCO_GCC=ack33w6
CFGS=C-start-held-bd0,C-start-held-bd1
LOG=$CRR/gco-cgrp.log
cd "$P"
step() { local tag=$1; shift
  local f m; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); m=$(free -g | awk '/Mem/{print $7}')
  [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk ${f} GB" >> $LOG; exit 4; }
  while [ "$m" -lt 12 ]; do echo "$(date +%T) WAIT mem ${m} GB" >> $LOG; sleep 120; m=$(free -g | awk '/Mem/{print $7}'); done
  echo "$(date +%T) START $tag (disk ${f} GB, mem avail ${m} GB)" >> $LOG
  nice -n 10 "$@" || { echo "$(date +%T) FAILED $tag" >> $LOG; exit 1; }
  echo "$(date +%T) DONE $tag" >> $LOG; }
mkdir -p $W/cfg
GCO_CFGS=$CFGS step "build $CFGS" $PY gco.py buildm --jobs $J >> $W/cfg/buildm.log 2>&1
for c in ${CFGS//,/ }; do
  GCO_CFG=$c step "rows $c" $PY gco.py rows --jobs $RJ >> $W/cfg/$c/rows.log 2>&1
done
echo "$(date +%T) ALL DONE" >> $LOG
