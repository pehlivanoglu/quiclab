#!/usr/bin/env python3
"""FlowBot at clustering radius 0.4 (paper value) on the small sets, with the model output stored (note FB-2,
2026-11-28). fb_batch.py, fb_driver.py and the running chain are unchanged; this file reuses fb_batch.items.json and
fb_export.py, and runs fb_driver_r.py (released 9-voter path; only model_th differs).

    fb_batch_r.py run [--jobs N] [--only a,b]  -> FB/out-r04/<name>.v9.json (labels), .npz (model output), .clients;
                                                  FB/batch-r04.jsonl (cost per run)
Sets: kind emu (emulation lists 77 + 107, K6 E2 / E3), the 'together' runs left after S2/A1-removed-runs.csv, and
sim100. Not sim300, not sim1000, no fb* / CAKE run. Read only on run folders; tables in the scratchpad, removed after
each run.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fb_batch as B  # noqa: E402

TH = 0.4
OUT = HERE / "out-r04"
LOG = HERE / "batch-r04.jsonl"
SCRATCH = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/fb2/batch")
REMOVED = HERE.parent / "S2" / "A1-removed-runs.csv"


def items():
    rem = {r["run"] for r in csv.DictReader(open(REMOVED))}
    its = json.loads((HERE / "items.json").read_text())
    return [x for x in its if x["kind"] in ("emu", "together", "sim100") and x["name"] not in rem]


def one(it):
    import k5_contrib as K
    from runpath import resolve
    t0 = time.time()
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    work = SCRATCH / it["name"]
    work.mkdir(parents=True, exist_ok=True)
    try:
        sl = ["--slice", "60"] if it["kind"].startswith("sim") else []
        r = subprocess.run([sys.executable, str(HERE / "fb_export.py"), str(rd), str(work / "t"), "--work", str(work / "m"), *sl],
                           capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("export: " + r.stderr[-1500:])
        parts = sorted(str(p) for p in work.glob("t*.csv.gz"))
        t1 = time.time()
        r = subprocess.run([B.VENV, "-I", str(HERE / "fb_driver_r.py"), str(OUT / f"{it['name']}.v9.json"),
                            str(OUT / f"{it['name']}.npz"), str(TH), *parts], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("driver: " + r.stderr[-1500:])
        cost = {"export_s": round(t1 - t0, 1), "driver_s": round(time.time() - t1, 1)}
        shutil.copyfile(work / "t.clients", OUT / f"{it['name']}.clients")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {**it, **cost, "th": TH, "wall_s": round(time.time() - t0, 1)}


def one_w(it):
    try:
        return one(it)
    except Exception as ex:  # noqa: BLE001
        return {**it, "error": repr(ex)[:2000]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [x for x in its if x["name"] in keep]
    from collections import Counter
    print(len(its), Counter(x["kind"] for x in its), flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    done = {x["name"] for x in map(json.loads, LOG.read_text().splitlines()) if "error" not in x} if LOG.exists() else set()
    its = [x for x in its if x["name"] not in done]
    its.sort(key=lambda x: x["kind"] == "sim100")          # emulation first, sim100 last
    print(len(its), "runs to do", flush=True)
    with Pool(jobs, maxtasksperchild=1) as p, LOG.open("a") as fh:
        for k, r in enumerate(p.imap(one_w, its), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            print(f"  {k}/{len(its)} {r['name']} {r.get('wall_s', '')} {r.get('error', '')[:200]}", flush=True)
