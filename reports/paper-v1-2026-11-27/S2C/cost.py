#!/usr/bin/env python3
"""S2-C Task 2: what drives our per-event cost (simulation and emulation rows of S2-B), read only.
    cost.py  -> S2C/cost-ours.csv + stdout
Per run: clients, events, marked clients per event (inside the event, from the event list's marks), reader and merge
ms per event (c7._read timers in the S2-B rows), cost per marked client.
"""
import csv
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2b")
sys.path[:0] = [str(HERE.parent / "S2B")]
import s2b  # noqa: E402

caches = {it[2]: it[3] for _, it in s2b.items()}
out = []
for f in ("rows-emu.jsonl", "rows-sim.jsonl"):
    for x in open(SCR / f):
        r = json.loads(x)
        if "error" in r:
            continue
        d = pickle.loads(Path(caches[r["run"]]).read_bytes())
        ins = [len(m[0]) for m in d["marks"]]
        outs = [len(m[1]) for m in d["marks"]]
        v2 = r["methods"]["v2"]
        ms = v2["reader_ms_per_event"] + v2["ms_per_event"]
        out.append({"set": r["set"], "run": r["run"], "clients": r["clients"], "events": r["events"],
                    "marked_mean": float(np.mean(ins)) if ins else 0.0, "judged_mean": float(np.mean([a + b for a, b in zip(ins, outs)])) if ins else 0.0,
                    "reader_ms": v2["reader_ms_per_event"], "merge_ms": v2["ms_per_event"], "ms": ms,
                    "ms_per_marked": ms / np.mean(ins) if ins and np.mean(ins) else None, "leaves": len(r["leaves"])})
with open(HERE / "cost-ours.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0]))
    w.writeheader()
    w.writerows(out)
grp = {}
for o in out:
    k = "emulation" if not o["set"].startswith("simulation") else ("100" if o["clients"] <= 150 else "300" if o["clients"] <= 500 else "1000")
    grp.setdefault(k, []).append(o)
for k, v in grp.items():
    q = lambda key: f"{np.median([x[key] for x in v]):.3g}"  # noqa: E731
    print(k, len(v), "clients", q("clients"), "leaves", q("leaves"), "events", q("events"), "marked/event", q("marked_mean"),
          "judged/event", q("judged_mean"), "reader ms", q("reader_ms"), "merge ms", q("merge_ms"), "ms", q("ms"),
          "ms/marked", f"{np.median([x['ms_per_marked'] for x in v if x['ms_per_marked']]):.4f}")
for o in sorted([o for o in out if o["set"].startswith("simulation") and o["clients"] > 150], key=lambda o: o["clients"]):
    print(f"  {o['run'][:40]:40s} cl {o['clients']} lv {o['leaves']} ev {o['events']} marked {o['marked_mean']:.0f} reader {o['reader_ms']:.2f} merge {o['merge_ms']:.2f}")
