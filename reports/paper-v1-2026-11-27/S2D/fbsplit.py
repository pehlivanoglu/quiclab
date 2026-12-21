#!/usr/bin/env python3
"""S2-D: FlowBot single-core CPU cost per 1.5 s window split into parts, from fb_gpu_run.py output (S2D/cpu-split/*.cpu.json).
    fbsplit.py  -> S2D/fb-cpu-split.md + stdout
Parts per window (fb_gpu.py): stage 1 (random forest), model (CNN forward, incl. tensor build), clustering (cluster()),
prep (segment to array). Warm-up windows (first 10 per run) left out. 'Without the model' = prep + stage 1 + clustering.
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
D = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "cpu-split"
rows = {}
for f in sorted(D.glob("*.cpu.json")):
    d = json.loads(f.read_text())
    n = f.name[:-9]
    T = [t for t in d["timing"] if not t["warm"]]
    nf = T[0]["n_flow"] if T else 0
    key = "8-20 (emulation)" if nf < 50 else str(round(nf, -2))
    rows.setdefault(key, []).append((n, T))
L = ["| clients (FlowBot table) | runs | windows | stage 1 p50 / p90 ms | model p50 / p90 ms | clustering p50 / p90 ms | "
     "prep p50 / p90 ms | total p50 / p90 ms | without the model p50 / p90 ms | bottlenecked flows p50 |",
     "|---|---|---|---|---|---|---|---|---|---|"]
q = lambda v: f"{np.percentile(v, 50):.1f} / {np.percentile(v, 90):.1f}"  # noqa: E731
for k in sorted(rows, key=lambda k: (k != "8-20 (emulation)", float(k) if k[0].isdigit() and "-" not in k else 0)):
    T = [t for _, ts in rows[k] for t in ts]
    ms = lambda key: [1000 * t[key] for t in T]  # noqa: E731
    model = [1000 * (t["h2d"] + t["model"] + t["d2h"]) for t in T]
    tot = [1000 * (t["stage1"] + t["prep"] + t["h2d"] + t["model"] + t["d2h"] + t["cluster"]) for t in T]
    nom = [1000 * (t["stage1"] + t["prep"] + t["cluster"]) for t in T]
    few = " (few runs)" if len(rows[k]) < 3 else ""
    L.append(f"| {k}{few} | {len(rows[k])} | {len(T)} | {q(ms('stage1'))} | {q(model)} | {q(ms('cluster'))} | {q(ms('prep'))} | "
             f"{q(tot)} | {q(nom)} | {np.median([t['btnk'] for t in T]):.0f} |")
L += ["", "Measured on real windows, one core (torch threads 1, random forest n_jobs None), Intel Core i7-13700KF, "
      "torch 1.11.0+cpu. Warm-up: first 10 windows of each run left out."]
(HERE / "fb-cpu-split.md").write_text("\n".join(L) + "\n") if len(sys.argv) == 1 else None
print("\n".join(L))
