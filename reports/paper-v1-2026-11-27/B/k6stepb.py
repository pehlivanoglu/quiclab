#!/usr/bin/env python3
"""Step-B rows (GT-L GT3 source B, GT-Q / GT-H, stimuli) for the 66 K6 non-gate runs, by B4/b4.py's worker unchanged
(copy outside quiclab, stepb_rows._worker on the copy, copy deleted; original folder state compared)."""
import json
import sys
from multiprocessing import Pool
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "paper-v1-2026-11-26" / "B4")]
import b4  # noqa: E402
K6 = HERE.parents[2] / ".runs" / "2026-11-27_0036_v4-K6"
if __name__ == "__main__":
    out = HERE / "k6-stepb.jsonl"
    done = {json.loads(x)["run"] for x in out.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} if out.exists() else set()
    its = [{"run": rd.name, "campaign": rd.parent.name, "path": str(rd), "family": "K6 " + rd.name.split("-")[1]}
           for rd in sorted(K6.glob("v4-E*")) if rd.name not in done]
    print(len(its), "runs", flush=True)
    with Pool(8, maxtasksperchild=2) as p, out.open("a") as fh:
        for i, r in enumerate(p.imap_unordered(b4.worker, its), 1):
            fh.write(json.dumps(r, default=float) + "\n"); fh.flush()
            print(f"  {i}/{len(its)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)
