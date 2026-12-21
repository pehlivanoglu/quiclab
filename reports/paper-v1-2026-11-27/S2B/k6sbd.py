#!/usr/bin/env python3
"""S2-B: window labels of RFC 8382 SBD (rmcatSBD), dcSBD and DCW on the 24 K6 E2 / E3 grouping runs, which had none.
Each run goes through scope-2026-11-20/sbd8.worker unchanged (same inputs and calls as the 77 / 107 labels; folder state
checked; nothing written into a run folder). Wall time per run recorded (cost, B3).

    k6sbd.py [--jobs N]  -> S2B/k6-sbd-labels.jsonl
"""
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
sys.path[:0] = [str(REP / "scope-2026-11-20"), str(REP / "k5-contrib-2026-11-19"), str(REP)]
import sbd8  # noqa: E402

K6 = REP.parent / ".runs" / "2026-11-27_0036_v4-K6"


def w(it):
    t = time.time()
    c = time.process_time()
    r = sbd8.worker(it)
    r["wall_s"] = round(time.time() - t, 2)
    r["cpu_s_parent"] = round(time.process_time() - c, 2)
    return r


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = [{"run": p.name, "path": str(p)} for p in sorted(K6.glob("v4-E2-*")) + sorted(K6.glob("v4-E3-*"))]
    if "--only" in a:
        its = its[:int(a[a.index("--only") + 1])]
    out = HERE / ("k6-sbd-test.jsonl" if "--only" in a else "k6-sbd-labels.jsonl")
    print(len(its), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=2) as p, out.open("w") as fh:
        for r in p.imap_unordered(w, its):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(r["run"], r.get("wall_s"), r.get("error", ""), flush=True)
