#!/usr/bin/env python3
"""B2 step 1: window labels of DCW, rmcatSBD and dcSBD on the runs sbd8 did not cover.

    labels.py [--jobs N]  -> B2/rows.jsonl (resume-safe)

Runs = dev 77 (testbed-facts-2026-11-25/dev-runs.txt) + the held-out runs missing from
scope-2026-11-20/sbd8/rows.jsonl (6 v4-L6-ppar). Each run goes through sbd8.worker unchanged (same
inputs, same method calls, folder-state check before / after); nothing is written into a run folder.
"""
from __future__ import annotations

import argparse
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REP = HERE.parents[1]
sys.path[:0] = [str(REP / "scope-2026-11-20"), str(REP / "k5-contrib-2026-11-19")]   # as sbd8.rows
import sbd8  # noqa: E402

FACTS = REP / "testbed-facts-2026-11-25"
OUT = HERE / "rows.jsonl"


def items() -> list[dict]:
    have = {json.loads(x)["run"] for x in (sbd8.OUT / "rows.jsonl").read_text().splitlines()
            if x.strip() and '"error"' not in x[:300]}
    paths = (FACTS / "dev-runs.txt").read_text().split() + \
        [p for p in (FACTS / "heldout-runs.txt").read_text().split() if Path(p).name not in have]
    return [{"run": Path(p).name, "path": p} for p in paths]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args()
    its = items()
    done = {json.loads(x)["run"] for x in OUT.read_text().splitlines() if x.strip() and '"error"' not in x[:300]} \
        if OUT.exists() else set()
    todo = [i for i in its if i["run"] not in done]
    print(f"{len(its)} runs, {len(todo)} to do", flush=True)
    with OUT.open("a") as fh, Pool(a.jobs, maxtasksperchild=4) as p:
        for k, r in enumerate(p.imap_unordered(sbd8.worker, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {k}/{len(todo)} {r['run']} {r.get('error', '')}", flush=True)


if __name__ == "__main__":
    main()
