#!/usr/bin/env python3
"""C11 (user go 2026-11-27, "tmm rakipleri calistir"): window labels of DCW, rmcatSBD (RFC 8382) and dcSBD on the 60
'together' runs, by scope-2026-11-20/sbd8.worker unchanged (the B2 step-1 worker: same inputs and method calls,
folder-state check before / after; nothing written into a run folder).

    b2labels.py [--jobs N] -> C11/b2-labels.jsonl   (run = the C11 name, i.e. '...r2@K3' for the superseded copy)
"""
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
sys.path[:0] = [str(REP / "scope-2026-11-20"), str(REP / "k5-contrib-2026-11-19"), str(REP)]
import sbd8  # noqa: E402

OUT = HERE / "b2-labels.jsonl"

if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = [{"run": x["name"], "path": x["path"]} for x in json.loads((HERE / "runs.json").read_text())]
    print(len(its), "runs", flush=True)
    with OUT.open("w") as fh, Pool(jobs, maxtasksperchild=4) as p:
        for k, r in enumerate(p.imap_unordered(sbd8.worker, its), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {k}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)
