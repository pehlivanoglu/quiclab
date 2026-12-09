#!/usr/bin/env bash
# Usage: scale.sh <scratch dir> [cc] [with-tcp]   (cc default bbr; bbr1 -> results quic-bbr1-n<N>.json, QUIC 300 run kept
# in simulation/quic/runs/quic-scale-bbr1; with-tcp -> TCP measured again, results tcp-with-bbr1-n<N>.json; without it
# the TCP rows of the first set are reused). Load average (/proc/loadavg) recorded at each run's start and end.
# Speed / memory scaling, QUIC (--qack matched: the recorded ACK patch with the testbed-matched policy, user 2026-11-20:
# the only QUIC mode run) vs TCP stand-in (ack matched), same plans (user 2026-11-19 item 2,
# after K5). Plans: G1-type cell from the v4 planner (simlab/gen_plan.py, one shaped leaf, S-BURST, DEF, pfifo, seed 1,
# 335 s) at 50 / 100 / 1000 clients; 300 = the existing simulation/runs/scale300/plan-n300 (read only), so the QUIC
# 300 run is the counterpart of the corrected 300-client TCP run (near-miss comparison). All with --fast-links.
# Router trace as stage C: full (= the one leaf + upstream) up to 300, none at 1000. Sim wall / peak RSS from
# sim/meta.json (simulator process only). GT-Q health only on the QUIC 300 run (Q4 at scale). Per run: health-lite and
# the disconnect table (light), sizes; then the scratch run folder is deleted (outside quiclab/; the numbers are kept
# in $REP). The QUIC 300 run is written straight to its permanent place (user 2026-11-20):
# simulation/quic/runs/quic-scale/sim-Cs-G1-sburst-n300-pfifo-r1-fast (same run name as the TCP 300 run; the parent
# folder quic-scale keeps its tick-cache key apart). It is never deleted or overwritten here: if it exists without its
# numbers file, the script stops and asks.
#
#   started after the QUIC B2 matched set by the single command in reports/sim-quic/postk5/command.md
set -uo pipefail
cd "$(dirname "$0")/../.."          # quiclab/
PY=.venv/bin/python3
D="$1"
CC="${2:-bbr}"          # QUIC controller (user 2026-11-21: bbr1); bbr = the first scaling set (results quic-n<N>.json)
WITH_TCP="${3:-}"       # "with-tcp": measure the TCP stand-in again in the same session (same machine load)
QL=quic; [[ $CC == bbr ]] || QL="quic-${CC//:/}"                 # result names / labels
TL=tcp;  [[ -n $WITH_TCP && $CC != bbr ]] && TL="tcp-with-${CC//:/}"
QDIR=simulation/quic/runs/quic-scale; [[ $CC == bbr ]] || QDIR="simulation/quic/runs/quic-scale-${CC//:/}"
EXT=$(head -1 .external-disk 2>/dev/null)   # read-only fallback for moved inputs (user 2026-11-21: plan-n300 may be on the HDD)
REP=reports/sim-quic/scale
mkdir -p "$D/plans" "$D/quic-scale" "$D/tcp-scale" "$REP"
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "start $(date -Is) free_gb $(df -BG --output=avail / | tail -1 | tr -dc 0-9)"
for N in 50 100 1000; do
  [[ -e "$D/plans/plan-n$N/v3-plan.json" ]] || $PY simulation/simlab/gen_plan.py "$D/plans/plan-n$N" --clients $N --point DEF --aqm pfifo --seed 1 > /dev/null
done
plan() { if [[ $1 == 300 ]]; then p=simulation/runs/scale300/plan-n300; [[ -e $p || -z $EXT ]] && echo $p || echo "$EXT/$p"; else echo "$D/plans/plan-n$1"; fi; }

one() {   # transport N
  local T=$1 N=$2 out
  local keep=0
  local L=$T; [[ $T == quic ]] && L=$QL || L=$TL
  out="$D/$L-scale/n$N"
  [[ $T == quic && $N == 300 ]] && { keep=1; out=$QDIR/sim-Cs-G1-sburst-n300-pfifo-r1-fast; }
  if [[ -e "$REP/$L-n$N.json" ]]; then echo "$L n$N done before"; return; fi
  if (( keep )); then
    [[ ! -e "$out" ]] || { echo "$out exists without $REP/$L-n$N.json: nothing is overwritten under quiclab/; ask"; exit 1; }
    mkdir -p "$(dirname "$out")"
  else
    rm -rf "$out"
  fi
  local free; free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
  (( free >= 20 )) || { echo "free disk ${free} GB < 20 GB: stopping before $T n$N"; exit 1; }
  local opts=(--seed 1 --fast-links)
  [[ $N == 1000 ]] && opts+=(--trace none)
  [[ $T == quic && $N == 300 ]] || opts+=(--no-health)
  echo "== $L n$N $(date +%T) load $(cut -d' ' -f1 /proc/loadavg)"
  export LOAD_START=$(cut -d' ' -f1 /proc/loadavg)
  if [[ $T == quic ]]; then
    $PY simulation/quic/qrun.py "$(plan $N)" "$out" "${opts[@]}" --qack matched --cc "$CC" --ack matched > "$D/$L-n$N.out" 2>&1
  else
    $PY simulation/simlab/run.py "$(plan $N)" "$out" "${opts[@]}" --ack matched > "$D/$L-n$N.out" 2>&1
  fi || { echo "   FAILED ($D/$L-n$N.out)"; tail -5 "$D/$L-n$N.out"; return; }
  export LOAD_END=$(cut -d' ' -f1 /proc/loadavg)
  grep "quicsim done" "$out/logs/quicsim.log"
  $PY simulation/simlab/health_lite.py "$out" --json "$REP/$L-n$N-health-lite.json" || true
  $PY simulation/simlab/disconnects.py "$out" --json "$REP/$L-n$N-disconnects.json" > /dev/null || true
  $PY - "$out" "$REP/$L-n$N.json" "$N" "$L" <<'PY'
import json, sys
from pathlib import Path
out, dest, n, t = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
m = json.loads((out / "sim" / "meta.json").read_text())
log = (out / "logs" / "quicsim.log").read_text().splitlines()
sub = lambda p: sum(f.stat().st_size for f in (out / p).rglob("*") if f.is_file()) if (out / p).exists() else 0
dur = 335.0
row = {"transport": t, "clients": n, "sim_s": dur, "wall_s": m["wall_s"], "wall_per_sim_s": round(m["wall_s"] / dur, 4),
       "peak_rss_mb": m["peak_rss_mb"], "late_arrivals": m["late_arrivals"], "bytes": m["bytes"],
       "router_trace_bytes": sub("router-trace"), "gtq_health": m["gtq_health"], "build": m["build"],
       "transport_meta": m.get("transport"), "done_line": [l for l in log if l.startswith("quicsim done")][-1:],
       "load_start": __import__("os").environ.get("LOAD_START"), "load_end": __import__("os").environ.get("LOAD_END")}
dest.write_text(json.dumps(row, indent=1) + "\n")
print(json.dumps({k: row[k] for k in ("transport", "clients", "wall_s", "peak_rss_mb", "bytes")}))
PY
  (( keep )) || rm -rf "$out"
}

for N in 50 100 300 1000; do
  one tcp $N
  one quic $N
done
echo "end $(date -Is) free_gb $(df -BG --output=avail / | tail -1 | tr -dc 0-9)"
echo QUIC_SCALE_DONE
