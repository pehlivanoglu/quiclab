#!/usr/bin/env bash
# QUIC smoke batch (README.md "Status"; user 2026-11-19: during K5 only tiny smoke runs, 1 core, nice 19, guard).
# 2 and 10 clients, 8 simulated seconds each, one run at a time. Outputs go to a temporary folder outside quiclab/.
#
#   python3 reports/batch_guard.py auto --session sim --what "QUIC smoke (2 / 10 clients, 8 s)" --cores 1 \
#       --expect HH:MM -- nice -n 19 bash simulation/quic/smoke.sh <smoke dir with in2/ and in10/>
#
# Runs (2 clients unless noted):
#   q-a, q-b        default ACK (unmodified picoquic), twice                 Q1a byte-identical repeat
#   q-notag         QUICSIMQ_NO_TAG=1                                        Q0 tag changes nothing on the wire
#   q-rvs, q-glob   QUICSIM_EXTRA_RVS=7 / QUICSIM_GLOBAL_ROUTING=1           Q1b fixed random streams
#   q-fixed         --qack fixed (2 packets / 25 ms)
#   q-matched       --qack matched (the stage C TCP profile)
#   tcp             TCP stand-in, untouched stage C build, --ack matched     side-by-side reference
#   q10, q10-matched, tcp10: 10 clients                                       speed / memory
# Then simulation/quic/smoke_check.py writes the comparison.
# qrun.py's default became --qack matched on 2026-11-20: the default-ACK smoke runs name --qack picoquic explicitly.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
QL="$(cd "$HERE/../.." && pwd)"
SM="$1"
PY="$QL/.venv/bin/python3"
Q="$SM/out/quic-smoke"
T="$SM/out/tcp-smoke"
mkdir -p "$Q" "$T"
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
cd "$QL"

q() {   # name input [env=...] [qrun options]
  local name=$1 in=$2
  shift 2
  echo "== $name $(date +%T)"
  local envs=() opts=()
  for a in "$@"; do if [[ $a == *=* && $a != --* ]]; then envs+=("$a"); else opts+=("$a"); fi; done
  env "${envs[@]}" "$PY" simulation/quic/qrun.py "$SM/$in" "$Q/$name" --seed 1 "${opts[@]}" > "$SM/out/$name.out" 2>&1 \
    && echo "   ok" || { echo "   FAILED (see $SM/out/$name.out)"; tail -5 "$SM/out/$name.out"; }
}

q q-a in2 --qack picoquic
q q-b in2 --qack picoquic
q q-notag in2 QUICSIMQ_NO_TAG=1 --qack picoquic
q q-rvs in2 QUICSIM_EXTRA_RVS=7 --qack picoquic
q q-glob in2 QUICSIM_GLOBAL_ROUTING=1 --qack picoquic
q q-fixed in2 --qack fixed
q q-matched in2 --qack matched
echo "== tcp $(date +%T)"
"$PY" simulation/simlab/run.py "$SM/in2" "$T/tcp" --seed 1 --ack matched > "$SM/out/tcp.out" 2>&1 && echo "   ok" || echo "   FAILED"
q q10 in10 --qack picoquic
q q10-matched in10 --qack matched
echo "== tcp10 $(date +%T)"
"$PY" simulation/simlab/run.py "$SM/in10" "$T/tcp10" --seed 1 --ack matched > "$SM/out/tcp10.out" 2>&1 && echo "   ok" || echo "   FAILED"
"$PY" simulation/quic/smoke_check.py "$SM/out" > "$SM/out/check.md" 2>&1
echo "== done $(date +%T); $SM/out/check.md"
