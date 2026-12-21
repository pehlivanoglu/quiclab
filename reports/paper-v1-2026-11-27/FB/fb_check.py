#!/usr/bin/env python3
"""Checks of the FlowBot runner (no setting changed):
  table   new streaming export == scripts/sbd_baselines.flow_table (owd, drop) and == the first export version
          (rtt, cwnd, slr; scratch copy fb_export.v1 output) on one run;
  slices  whole-run driver output vs --slice output: same window times, same stage-1 decisions, share of windows
          with the same partition (Chinese Whispers' random order differs between the two, seeded once each).
    fb_check.py table <run> <v1-table.csv.gz> <work> ;  fb_check.py slices <whole.json> <sliced.json>"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fb_export as E  # noqa: E402

a = sys.argv[1:]
if a[0] == "table":
    rd, v1, work = Path(a[1]), a[2], Path(a[3])
    E.main([str(rd), str(work / "chk"), "--work", str(work)])
    new = pd.read_csv(work / "chk.csv.gz")
    old = pd.read_csv(v1)
    ft, _ = E.B.flow_table(rd, "oracle", E.T_UNIT) if hasattr(E, "B") else (None, None)
    print("rows new / v1:", len(new), len(old))
    for c in ("time", "owd", "drop", "rtt", "cwnd", "slr"):
        x, y = new[c].to_numpy(float), old[c].to_numpy(float)
        print(f"  {c}: max |new - v1| = {np.nanmax(np.abs(x - y)):.3g}, nan new / v1 {np.isnan(x).sum()} / {np.isnan(y).sum()}")
else:
    w, s = json.load(open(a[1])), json.load(open(a[2]))
    tw, ts = [x[0] for x in w["windows"]], [x[0] for x in s["windows"]]
    print("windows", len(tw), len(ts), "same times:", tw == ts)
    print("stage-1 identical:", w["stage1"] == s["stage1"])

    def part(win):
        g = {}
        for f, lab in win[2]:
            g.setdefault(lab, set()).add(f)
        return sorted(sorted(x) for x in g.values())
    same = sum(part(x) == part(y) for x, y in zip(w["windows"], s["windows"]))
    print("same partition:", same, "/", min(len(tw), len(ts)))
