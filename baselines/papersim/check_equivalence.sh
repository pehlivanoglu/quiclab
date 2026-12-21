#!/usr/bin/env bash
# papersim vs the project's simulator: rerun one short stage B2 reference run (one server, no forced paths, UDP
# background) through papersim and compare every simulator output file byte for byte. ~10 s, 1 core.
# Run after building papersim and after any change to the simulator. Output: $OUT (outside quiclab).
#   bash baselines/papersim/check_equivalence.sh [OUT]
set -euo pipefail
QL=$(cd "$(dirname "$0")/../.." && pwd)
OUT=${1:-/home/ubuntu/analysis-cache/papersim-check}
REF=$QL/simulation/quic/runs/quic-b2-matched-bbr1/sim-B-A1-calm-base-codel-r2
NEW=$OUT/quic-check/sim-B-A1-calm-base-codel-r2
TB=$(python3 -c "import json;print(json.load(open('$REF/sim/meta.json'))['testbed_run'])")
rm -rf "$NEW"; mkdir -p "$(dirname "$NEW")"
nice -n 19 "$QL/.venv/bin/python3" "$QL/baselines/papersim/simrun.py" "$TB" "$NEW" --seed 2 --qack matched --cc bbr1 \
  --no-health > "$NEW.out" 2>&1 || { echo "simulation FAILED (see $NEW.out)"; echo "RESULT: FAIL"; exit 1; }
python3 - "$REF" "$NEW" <<'PY'
import hashlib, sys
from pathlib import Path
ref, new = map(Path, sys.argv[1:])
files = sorted(p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file())
files = [f for f in files if not f.startswith(("sim/meta.json", "logs/", "gt-flowbot/", "gt-hayes/"))]
h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
bad = [f for f in files if not (ref / f).exists() or h(ref / f) != h(new / f)]
print(f"{len(files)} files compared, {len(bad)} differ")
for f in bad[:20]: print("  DIFF", f)
print("RESULT:", "IDENTICAL" if not bad else "DIFFERENT")
PY
