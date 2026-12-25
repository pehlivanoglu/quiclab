#!/usr/bin/env bash
# Wait until seed 1 of a K8 campaign has ended, then start seed 2 in the same folder. The user starts it, in tmux.
#
#   bash scripts/k8_seed2_after_seed1.sh <campaign dir> [check interval s, default 900]
#
# Seed 2 starts only if the seed-1 driver is gone AND the manifest says it reached its end (`finished` later than
# `started`). After Ctrl-C, a crash or a disk stop there is no such mark: nothing is started, exit 1.
set -euo pipefail
cd "$(dirname "$0")/.."
dir="${1:?campaign dir}"; every="${2:-900}"
[[ -f "$dir/manifest.yaml" ]] || { echo "no manifest.yaml in $dir"; exit 1; }
exec 9>"$dir/.seed2-wait.lock"
flock -n 9 || { echo "another waiter is already running for $dir"; exit 1; }
say() { echo "$(date '+%F %T') $*" | tee -a "$dir/seed2-wait.log"; }
stamp() { sed -n "s/^$1: *'\{0,1\}\([^']*\)'\{0,1\}\$/\1/p" "$dir/manifest.yaml"; }

while pgrep -f "k8_suite\.py --run .*$(basename "$dir")" >/dev/null; do
  say "seed 1 still running; $(ls -d "$dir"/k8-*-r1 2>/dev/null | wc -l) runs started; next check in $every s"
  sleep "$every" 9>&-
done

started="$(stamp started)"; finished="$(stamp finished)"
if [[ -z "$finished" || "$finished" < "$started" ]]; then
  say "STOP: the driver is gone but seed 1 did not reach its end. Seed 2 NOT started. Resume seed 1, then run this again:"
  say "  bash scripts/run_k8.sh seed 1 $dir"
  exit 1
fi
failed="$(sed -n 's/^  \(k8-.*-r1\): failed$/\1/p' "$dir/manifest.yaml" | tr '\n' ' ')"
say "seed 1 ended $finished; failed runs: ${failed:-none}. Starting seed 2."
exec 9>&-
exec bash scripts/run_k8.sh seed 2 "$dir"
