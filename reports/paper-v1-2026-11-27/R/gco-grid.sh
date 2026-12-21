#!/usr/bin/env bash
# C (independent GCC + normalised F1, no CUSUM, no F4) at trendline window W = 6 and 5:
# detection (946) + grouping (276) for {ungated, hold-gated} x {onset at alarm start, back-dated onset}. G 0.5 / cap 1.5 fixed.
# Resume-safe (each step skips done runs; each config writes DONE). Usage: gco-grid.sh [JOBS] [ROWS_JOBS]
set -uo pipefail
J=${1:-16}; RJ=${2:-5}
CRR=/home/ubuntu/analysis-cache/paper-v1-2026-11-27
P=/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/R
PY=/home/ubuntu/Research/Repos/multirelay/quiclab/.venv/bin/python3
export ERRW_CACHE=$CRR/errw-cache PYTHONWARNINGS=ignore OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 GCO_VARIANT=INDEP
LOG=$CRR/gco-grid.log
cd "$P"
chk() { local f m; f=$(df --output=avail -BG / | tail -1 | tr -dc 0-9); m=$(free -g | awk '/Mem/{print $7}')
  [ "$f" -lt 20 ] && { echo "$(date +%T) STOP disk ${f}GB" >> $LOG; exit 4; }
  while [ "$m" -lt 12 ]; do echo "$(date +%T) WAIT mem ${m}GB" >> $LOG; sleep 120; m=$(free -g | awk '/Mem/{print $7}'); done; }
step() { local tag=$1; shift; chk; echo "$(date +%T) START $tag" >> $LOG
  nice -n 10 "$@" || { echo "$(date +%T) FAILED $tag" >> $LOG; return 1; }; echo "$(date +%T) DONE $tag" >> $LOG; }
grid() { # W
  export GCO_GCC=ack33w$1; local CR=$CRR/gco-INDEP-ack33w$1
  for bd in 0 1; do for h in ung held; do
    local key=gcc+indep-AF1; [ $h = held ] && key=gcc+indep-AF1-held
    local n=C-$h-g0.5-bd$bd; mkdir -p $CR/cfg/$n; [ -f $CR/cfg/$n/DONE ] && continue
    export GCO_CFG=$n GCO_SPANKEY=$key GCO_BACKDATE=$bd GCO_GAP=0.5 GCO_OURS=0
    step "w$1 $n build" $PY gco.py build --jobs $J >> $CR/cfg/$n/build.log 2>&1 || continue
    step "w$1 $n rows" $PY gco.py rows --jobs $RJ >> $CR/cfg/$n/rows.log 2>&1 || continue
    touch $CR/cfg/$n/DONE
  done; done
  unset GCO_CFG GCO_SPANKEY GCO_BACKDATE GCO_GAP GCO_OURS
}
grid 6
mkdir -p $CRR/gccack33w5 $CRR/gco-INDEP-ack33w5
step "w5 spans" $PY gccack.py --jobs $J --group-ms 33 --window 5 >> $CRR/gccack33w5/run.log 2>&1 || exit 1
step "w5 onsets" $PY gccack_onset.py --jobs $J --window 5 >> $CRR/gccack33w5/onset.log 2>&1 || exit 1
GCO_GCC=ack33w5 step "w5 det" $PY gco.py det --jobs $J >> $CRR/gco-INDEP-ack33w5/det.log 2>&1 || exit 1
grid 5
echo "$(date +%T) GRID ALL DONE" >> $LOG
