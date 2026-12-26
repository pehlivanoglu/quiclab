#!/usr/bin/env bash
# K8 (experiments/k8/k8_suite.py, design docs/design/experiment-matrix.md). The user starts it, in tmux.
#
#   bash experiments/k8/run_k8.sh smoke rate|cc|topo|events|retest [campaign dir]   # short check runs, one new part each
#   bash experiments/k8/run_k8.sh seed 1 [campaign dir] [max runs]           # every scenario once (seed 1); ABR rows skipped
#   bash experiments/k8/run_k8.sh seed 2 <same campaign dir> [max runs]       # then every scenario again (seed 2)
#   bash experiments/k8/run_k8.sh campaign [campaign dir] [max runs]         # both seeds in one go (seed 1 first)
#
# Resume: give the same campaign folder; finished runs are kept. The runner stops before a run when < 20 GB is free.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY="${PY:-.venv/bin/python3}"
"$PY" -c 'import sys; assert sys.version_info >= (3, 12), sys.version' || { echo "need Python >= 3.12 at $PY"; exit 1; }
what="${1:?smoke <set> | campaign}"
if [[ "$what" == smoke ]]; then
  set_="${2:?smoke set: rate | cc | topo | events | retest}"
  dir="${3:-.runs/$(date +%Y-%m-%d_%H%M)_k8-smoke-$set_}"
  mkdir -p "$dir"; echo "k8 smoke $set_: $dir"
  "$PY" experiments/k8/k8_suite.py --run --smoke "$set_" --campaign "$dir" 2>&1 | tee -a "$dir/run.log"
elif [[ "$what" == seed ]]; then
  rep="${2:?seed 1 | seed 2}"
  dir="${3:-.runs/$(date +%Y-%m-%d_%H%M)_k8}"
  extra=(--rep "$rep"); [[ -n "${4:-}" ]] && extra+=(--max-runs "$4")
  mkdir -p "$dir"; echo "k8 seed $rep: $dir"
  "$PY" experiments/k8/k8_suite.py --run --campaign "$dir" "${extra[@]}" 2>&1 | tee -a "$dir/run.log"
elif [[ "$what" == campaign ]]; then
  dir="${2:-.runs/$(date +%Y-%m-%d_%H%M)_k8}"
  extra=(); [[ -n "${3:-}" ]] && extra=(--max-runs "$3")
  mkdir -p "$dir"; echo "k8 campaign: $dir"
  "$PY" experiments/k8/k8_suite.py --run --campaign "$dir" "${extra[@]}" 2>&1 | tee -a "$dir/run.log"
else
  echo "usage: $0 smoke rate|cc|topo|events|retest [dir] | seed 1|2 [dir] [max runs] | campaign [dir] [max runs]"; exit 1
fi
