#!/usr/bin/env python3
"""Print C5 runs that are scored (events, episodes, windows present, last written >= 10 min ago) and not yet in
refine/evwin/sim-rows.jsonl. Used by run_c5auto.sh (user note 2026-11-23b item 5)."""
import json
import time
from pathlib import Path

import evwin as EV

done = {json.loads(x)["run"] for x in (EV.OUT / "sim-rows.jsonl").read_text().splitlines() if x.strip()} \
    if (EV.OUT / "sim-rows.jsonl").exists() else set()
for r in EV.sim_runs():
    rd = Path(r)
    if "-C5-" not in rd.name or rd.name in done:
        continue
    fs = [f for n in ("sim/events-E0.json", "sim/episodes-v2-owd.json", "grouping/windows.json")
          for f in (rd / n, rd / (n + ".zst")) if f.exists()]
    if len(fs) >= 3 and time.time() - max(f.stat().st_mtime for f in fs) > 600:
        print(r)
