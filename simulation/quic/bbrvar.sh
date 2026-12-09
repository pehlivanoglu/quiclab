#!/usr/bin/env bash
# BBR variant comparison (user 2026-11-21): picoquic "bbr1" (BBRv1, like the testbed's mvfst) and "bbr:H" (BBRv3 with
# the PTO startup re-entry extension off) on 6 B2 runs, --qack matched, next to the default (quic-b2-matched), the
# testbed and the TCP stand-in.
#   0. byte gate: the rebuilt binary (option string + per-algorithm phase mapping) with the default "bbr" must reproduce
#      2 quic-b2-matched runs byte for byte (health-lite.csv, written into the references by the analysis, is the only
#      allowed difference); a failure stops everything.
#   1. bbr1  -> simulation/quic/runs/quic-b2-matched-bbr1  (6 runs, simulated + frozen scoring as the B2 set)
#   2. bbr:H -> simulation/quic/runs/quic-b2-matched-bbrH  (same 6)
# ~15 min wall at 1 core, ~6 GB kept (2 x 6 runs + caches), gate runs in scratch (removed when identical).
# FLAG: picoquic's BBR is not mvfst's BBR.
#
#   setsid nohup python3 reports/batch_guard.py auto --session sim --cores 1 --what "QUIC BBR variants (12 runs + gate; <2 GB RAM)" \
#     -- nice -n 19 bash simulation/quic/bbrvar.sh <scratch dir> > simulation/runs/joblogs/quic-bbrvar.log 2>&1 < /dev/null & disown
set -uo pipefail
cd "$(dirname "$0")/../.."          # quiclab/
PY=.venv/bin/python3
D="$1"
REF=simulation/quic/runs/quic-b2-matched
SIX=sim-B-A2-sburst-def-pfifo-r1,sim-B-A2-sburst-def-pfifo-r2,sim-B-A2-sburst-def-pie-r1,sim-B-A2-sburst-def-pie-r2,sim-B-A4-hhier-def-pfifo-r1,sim-B-A1-calm-base-pfifo-r1
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
(( free >= 20 )) || { echo "free disk ${free} GB < 20 GB: not starting"; exit 1; }
echo "start $(date -Is) binary $(sha256sum simulation/quic/ns-3.48/build/scratch/quicsimq/ns3.48-quicsimq-optimized | cut -c1-16)"
mkdir -p "$D/quic-b2-matched"
for R in sim-B-A2-sburst-def-pfifo-r1 sim-B-A4-hhier-def-pfifo-r1; do
  TB=$($PY -c "import json;print(json.load(open('$REF/$R/sim/meta.json'))['testbed_run'])")
  rm -rf "$D/quic-b2-matched/$R"
  $PY simulation/quic/qrun.py "$TB" "$D/quic-b2-matched/$R" --seed 1 --qack matched > "$D/$R.out" 2>&1 || { echo "gate run $R FAILED"; exit 1; }
done
$PY simulation/simlab/rerun_diff.py "$REF" "$D/quic-b2-matched" reports/sim-quic/postk5/gate-bbrvar-build.md > /dev/null
$PY - reports/sim-quic/postk5/gate-bbrvar-build.md <<'PY' || { echo "GATE FAILED: rebuilt binary changes default bbr outputs; stopping"; exit 1; }
import re, sys
bad = []
for ln in open(sys.argv[1]):
    if ln.startswith("| sim-"):
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if c[2] != "identical" and any(re.sub(r" \(.*", "", x).strip() != "health-lite.csv" for x in c[3].split(";") if x.strip()):
            bad.append(c[0])
print("gate:", "identical (health-lite.csv only)" if not bad else f"DIFFERS {bad}")
sys.exit(1 if bad else 0)
PY
rm -rf "$D/quic-b2-matched"
for CC in bbr1 bbr:H; do
  echo "== $CC $(date +%T)"
  $PY simulation/quic/qstageb.py --qack matched --cc "$CC" --only "$SIX"
done
echo "end $(date -Is) free_gb $(df -BG --output=avail / | tail -1 | tr -dc 0-9)"
echo BBRVAR_DONE
