#!/usr/bin/env python3
"""FlowBot over the run sets (user 2026-11-27/28: both the released 9-voter setting and the nearest-neighbour side row,
emulation and simulation). Read only on run folders; tables in the scratchpad, removed after each run.

    fb_batch.py list                       -> FB/items.json (set, run name, run folder, clients)
    fb_batch.py run [--jobs N] [--only a,b] [--sets emu,together,sim100,sim300,sim1000]
                                           -> FB/out/<name>.v9.json, .v1.json, .clients ; FB/batch.jsonl (cost per run)

Sets: emulation dev 77, held-out 107, K6 E2 / E3 (C/build-rows.jsonl paths), the 60 scope-excluded 'together' runs
(C11/runs.json), simulation stage C frozen runs (cread.items paths). Simulation tables are written in 60 s slices
(fb_export --slice 60; equal to the whole-run output: fb_check.py slices, 399 / 399 windows, stage 1 identical).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
OUT = HERE / "out"
SCRATCH = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/fb/batch")
VENV = "/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/bin/python"
sys.path[:0] = [str(P1 / "C"), str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"),
                str(REP.parent / "scripts"), str(REP), str(REP / "k5-contrib-2026-11-19")]


def items():
    import cread
    out = []
    for s, det, run, _c, path in cread.items():
        if not path:
            continue
        if det == "v3" and not s.startswith("simulation"):
            out.append({"set": s, "kind": "emu", "name": run, "path": path})
        elif det == "frozen" and s.startswith("simulation"):
            n = 1000 if "n1000" in run else 300 if "n300" in run else 100
            out.append({"set": s, "kind": f"sim{n}", "name": run, "path": path})
    for x in json.loads((P1 / "C11" / "runs.json").read_text()):
        out.append({"set": "scope-excluded: together", "kind": "together", "name": x["name"], "path": x["path"]})
    seen, uniq = set(), []
    for x in out:
        if x["name"] not in seen:
            seen.add(x["name"])
            uniq.append(x)
    return uniq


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
        cost = {"export_s": round(t1 - t0, 1)}
        for v in (9, 1):
            dst = OUT / f"{it['name']}.v{v}.json"
            r = subprocess.run([VENV, "-I", str(HERE / "fb_driver.py"), str(dst), *parts, "--voters", str(v)],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"driver v{v}: " + r.stderr[-1500:])
            cost[f"v{v}_s"] = round(time.time() - t1, 1)
            t1 = time.time()
        shutil.copyfile(work / "t.clients", OUT / f"{it['name']}.clients")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {**it, **cost, "wall_s": round(time.time() - t0, 1)}


def one_w(it):
    try:
        return one(it)
    except Exception as ex:  # noqa: BLE001
        return {**it, "error": repr(ex)[:2000]}


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "list":
        its = items()
        (HERE / "items.json").write_text(json.dumps(its, indent=1))
        from collections import Counter
        print(len(its), Counter(x["kind"] for x in its))
    elif a[0] == "run":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = json.loads((HERE / "items.json").read_text())
        if "--sets" in a:
            keep = set(a[a.index("--sets") + 1].split(","))
            its = [x for x in its if x["kind"] in keep]
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [x for x in its if x["name"] in keep]
        OUT.mkdir(parents=True, exist_ok=True)
        done = {x["name"] for x in map(json.loads, (HERE / "batch.jsonl").read_text().splitlines())
                if "error" not in x} if (HERE / "batch.jsonl").exists() else set()
        its = [x for x in its if x["name"] not in done]
        print(len(its), "runs to do", flush=True)
        with Pool(jobs, maxtasksperchild=1) as p, (HERE / "batch.jsonl").open("a") as fh:
            for k, r in enumerate(p.imap_unordered(one_w, its), 1):
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                print(f"  {k}/{len(its)} {r['name']} {r.get('wall_s', '')} {r.get('error', '')[:200]}", flush=True)
