#!/usr/bin/env bash
# S2 measurement run (user GO 2026-11-26): 10,000 clients, layout T4x10m (= T4x10, 4 x 2,500 clients, but 30 simulated
# s: warm-up + 5 s, no surge), QUIC bbr1, --qack matched, untraced, reuse ports, fast links: the stage C driver's
# simulation command for this plan. Writes only to /home/ubuntu/sim10k-measure (outside quiclab/). No scoring.
# Gives: wall per simulated s, simulator peak RSS, bytes per simulated s, files per client (sim/meta.json, sizes).
# No timeout: `timeout` starts its own process group, which batch_guard's pause (killpg) does not reach
# (seen 2026-11-26). Refuses to start with < 30 GB free disk. Started by the user, under batch_guard.
set -uo pipefail
cd "$(dirname "$0")/../.."          # quiclab/
PY=.venv/bin/python3
D=/home/ubuntu/sim10k-measure
R=$D/quic-S2/sim-S2-T4x10m-n10000-pfifo-r1   # qrun.py: the run folder's parent must be named quic-*
mkdir -p "$D"
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
(( free >= 30 )) || { echo "free disk ${free} GB < 30 GB: not started"; exit 1; }
echo "start $(date -Is) free_gb $free load $(cut -d' ' -f1 /proc/loadavg)"
if [[ ! -e $D/plan/v3-plan.json ]]; then
  t0=$(date +%s)
  $PY -c "import sys; sys.path.insert(0, 'simulation/simlab'); import stagec_gen as g; from pathlib import Path; \
r = g.make(Path('$D/plan'), 10000, 'T4x10m', 'pfifo', 1, 'DEF', 'S2'); print(r['name'], r['duration'], r['leaves'])" || exit 1
  echo "plan generated in $(( $(date +%s) - t0 )) s"
fi
[[ ! -e $R ]] || { echo "$R exists: remove it first (outside quiclab)"; exit 1; }
mkdir -p "$(dirname "$R")"
/usr/bin/time -f "outer wall %e s, peak RSS (largest process) %M KB" -o "$D/time.txt" \
  nice -n 19 $PY simulation/quic/qrun.py "$D/plan" "$R" --qack matched --cc bbr1 \
  --seed 1 --ack matched --trace none --ports reuse --fast-links --no-health > "$D/sim.log" 2>&1
rc=$?
echo "simulation rc $rc $(date -Is)"; cat "$D/time.txt"
tail -2 "$D/sim.log" | cut -c1-600
echo "bytes $(du -sb $R | cut -f1)  files $(find $R -type f | wc -l)  free_gb $(df -BG --output=avail / | tail -1 | tr -dc 0-9)"
echo "end $(date -Is)"
