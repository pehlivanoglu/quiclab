#!/usr/bin/env bash
# Q0 / Q1 at B2 size (user 2026-11-21: command + cost; the user starts it). Two QUIC B2 runs (A2-sburst pfifo r1,
# A4-hhier pfifo r1), --qack matched as the B2 set, each four times into a scratch folder outside quiclab/:
#   repeat     plain re-run                                   Q1a: every file byte-identical to quic-b2-matched
#   rvs        QUICSIM_EXTRA_RVS=7                            Q1b: unchanged
#   glob       QUICSIM_GLOBAL_ROUTING=1                       Q1b: unchanged
#   notag      QUICSIMQ_NO_TAG=1                              Q0: every publisher -pkts / -sent file identical
# --no-health (GT-Q health is not compared: rerun_diff skips gtq-health.csv). Diff tables -> reports/sim-quic/postk5/.
# The scratch runs are removed only if every check is identical.
# ~8 simulations, ~6-8 min wall at 1 core, ~6 GB scratch at the peak. FLAG: picoquic's BBR is not mvfst's BBR.
#
#   setsid nohup python3 reports/batch_guard.py auto --session sim --cores 1 --what "QUIC Q0/Q1 at B2 size" \
#     -- nice -n 19 bash simulation/quic/q01_b2.sh <scratch dir> [bbr1] > simulation/runs/joblogs/quic-q01.log 2>&1 < /dev/null & disown
set -uo pipefail
cd "$(dirname "$0")/../.."          # quiclab/
PY=.venv/bin/python3
D="$1"
CC="${2:-bbr}"                       # BBR variant (user 2026-11-21): bbr (default) or bbr1 / bbr:H; reference = its B2 set
REF=simulation/quic/runs/quic-b2-matched
[[ $CC == bbr ]] || REF="$REF-${CC//:/}"
[[ -d $REF ]] || { echo "no reference set $REF for --cc $CC"; exit 1; }
REP=reports/sim-quic/postk5
[[ $CC == bbr ]] || { REP=reports/sim-quic/postk5/q01-${CC//:/}; mkdir -p "$REP"; }
RUNS="sim-B-A2-sburst-def-pfifo-r1 sim-B-A4-hhier-def-pfifo-r1"
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
(( free >= 20 )) || { echo "free disk ${free} GB < 20 GB: not starting"; exit 1; }
ok=1
for V in repeat rvs glob notag; do
  case $V in rvs) E="QUICSIM_EXTRA_RVS=7";; glob) E="QUICSIM_GLOBAL_ROUTING=1";; notag) E="QUICSIMQ_NO_TAG=1";; *) E="";; esac
  for R in $RUNS; do
    TB=$($PY -c "import json;print(json.load(open('$REF/$R/sim/meta.json'))['testbed_run'])")
    rm -rf "$D/quic-$V/$R"; mkdir -p "$D/quic-$V"
    echo "== $V $R $(date +%T)"
    env $E $PY simulation/quic/qrun.py "$TB" "$D/quic-$V/$R" --seed $(echo $R | grep -o 'r[0-9]$' | tr -d r) --qack matched --cc "$CC" --no-health > "$D/quic-$V/$R.out" 2>&1 \
      || { echo "   FAILED ($D/quic-$V/$R.out)"; ok=0; }
  done
  if [[ $V == notag ]]; then
    $PY - "$REF" "$D/quic-$V" $RUNS > "$REP/q0-notag-b2.md" <<'PY' || ok=0
import sys, hashlib
from pathlib import Path
ref, new, runs = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:]
bad = 0
print("| run | -pkts / -sent files | identical |\n|---|---|---|")
for r in runs:
    fs = sorted(p.relative_to(ref / r) for p in (ref / r / "publishers").rglob("*") if p.name.endswith(("-pkts.csv", "-sent.csv")))
    diff = [str(f) for f in fs if not (new / r / f).exists() or (new / r / f).read_bytes() != (ref / r / f).read_bytes()]
    bad += len(diff)
    print(f"| {r} | {len(fs)} | {'all' if not diff else 'DIFFER: ' + ', '.join(diff[:5])} |")
sys.exit(1 if bad else 0)
PY
  else
    $PY simulation/simlab/rerun_diff.py "$REF" "$D/quic-$V" "$REP/q1-$V-b2.md" > /dev/null || true
    # health-lite.csv exists only in the reference runs (written by the analysis 2026-11-21): the only allowed difference
    $PY - "$REP/q1-$V-b2.md" <<'PY' || ok=0
import re, sys
bad = []
for ln in open(sys.argv[1]):
    if ln.startswith("| sim-"):
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if c[2] != "identical":
            files = [re.sub(r" \(.*", "", x).strip() for x in c[3].split(";") if x.strip()]
            if any(f != "health-lite.csv" for f in files):
                bad.append(c[0])
sys.exit(1 if bad else 0)
PY
  fi
done
if (( ok )); then rm -rf "$D"/quic-repeat "$D"/quic-rvs "$D"/quic-glob "$D"/quic-notag; echo "Q0/Q1 ALL IDENTICAL; scratch removed"; else echo "Q0/Q1: DIFFERENCES or failures, scratch kept: $D"; fi
echo Q01_DONE
