#!/usr/bin/env python3
"""FBR diagnostic (user 2026-12-01): FlowBot's grouping with the true bottlenecked flows in place of its stage 1.
Separates the two stages: the model's vectors (stored in the test pass .npz, no model run) are clustered by FlowBot's
own cluster() exactly as the detection path does (FB/recluster.py: max_iter 10, n_voter 9, radius 0.4, seed 0), but
the flow labels given to it are the truth: a flow is 'bottlenecked' (-1) in a window when a hop on its path is in a
planned congestion window at the window's end (s <= t + 1.5 <= e + 0.5; s2b.plan_windows, the rule of fbscore.vectors),
otherwise it keeps a label of its own. FlowBot's code and the model unchanged; only the stage-1 input is replaced.
Read only on run folders and test-pass files.

    <quiclab venv> fbtruth.py spans [--jobs N]          -> ROOT/fbr/truth/<run>.json  {client: [[s, e + 0.5], ...]}
    <quiclab venv> fbtruth.py cluster <tag> [--jobs N]  -> TP/<tag>-truth/<run>.json (+ .clients), FlowBot venv per run
    <flowbot venv> fbtruth.py one <in.npz> <clients> <spans.json> <out.json>
Scoring: fbscore.py rows <tag>-truth; report <tag> <tag>-truth (and --min-leaf 10).
"""
import json
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = ROOT / "fbr" / "truth"
TP = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work/testpass")
FB_VENV = "/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/bin/python"
RADIUS = 0.4


def spans_one(item):
    import os
    os.environ["S2C_END"] = "1"
    sys.path.insert(0, str(HERE))
    import fbscore as S
    import cread
    sset, det, run, cache, path = item
    try:
        W, _ = S.s2b.plan_windows(path, {"leaves": {}})
        cl = {e["hop"]: e["clients"] for e in cread.run_meta(path)[4]}
        sp = {}
        for s, e, h in W:
            for c in cl.get(h, ()):
                sp.setdefault(c, []).append([float(s), float(e) + 0.5])
        (OUT / f"{run}.json").write_text(json.dumps(sp))
        return {"run": run, "windows": len(W), "clients": len(sp)}
    except Exception as ex:  # noqa: BLE001
        return {"run": run, "error": repr(ex)[:500]}


def one(npz, clients, spans, dst):
    """FlowBot venv: cluster the stored vectors with truth labels (FB/recluster.py's call, labels replaced)."""
    import random
    sys.path.insert(0, str(HERE.parent / "FB"))
    import fb_driver as F  # noqa: F401  (FlowBot src on the path)
    import numpy as np
    from siamese.cluster import cluster
    random.seed(0)
    np.random.seed(0)
    cl = Path(clients).read_text().split()
    sp = json.loads(Path(spans).read_text())
    d = np.load(npz)
    t, off, flow, z = d["t"], d["off"], d["flow"], d["z"]
    W, S1 = [], []
    t0 = time.process_time()
    for i in range(len(t)):
        a, b = off[i], off[i + 1]
        te = float(t[i]) + F.INTERVAL
        btl = [any(s <= te <= e for s, e in sp.get(cl[int(f)], ())) for f in flow[a:b]]
        fls = {int(f): (-1 if x else 1_000_000 + int(f)) for f, x in zip(flow[a:b], btl)}
        y, _, _ = cluster(z[a:b], max_iter=10, n_voter=9, th=RADIUS, flow_labels=fls)
        W.append([round(float(t[i]), 3), F.INTERVAL, [[int(f), int(v)] for f, v in zip(flow[a:b], y.tolist())]])
        S1.append([round(float(t[i]), 3), [[int(f), int(x)] for f, x in zip(flow[a:b], btl)]])
    with open(dst, "w") as fh:
        json.dump({"windows": W, "stage1": S1, "cpu_s": time.process_time() - t0,
                   "setting": {"vectors_of": npz, "stage1": "truth (planned congestion windows)", "model_th": RADIUS,
                               "n_voter": 9, "max_iter": 10}}, fh)


def cluster_one(arg):
    run, tag = arg
    od = TP / f"{tag}-truth"
    dst = od / f"{run}.json"
    rec = {"run": run, "tag": f"{tag}-truth"}
    if dst.exists():
        return {**rec, "skipped": True}
    src = TP / tag
    t0 = time.time()
    r = subprocess.run([FB_VENV, "-I", str(Path(__file__)), "one", str(src / f"{run}.npz"), str(src / f"{run}.clients"),
                        str(OUT / f"{run}.json"), str(dst)], capture_output=True, text=True)
    if r.returncode:
        rec["error"] = r.stderr[-1500:]
    else:
        (od / f"{run}.clients").write_text((src / f"{run}.clients").read_text())
    rec["wall_s"] = round(time.time() - t0, 1)
    return rec


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "one":
        one(*a[1:5])
        sys.exit()
    import os
    os.environ["S2C_END"] = "1"
    sys.path.insert(0, str(HERE))
    import fbscore as S
    its = [it for _k, it in S.items()]
    if a[0] == "spans":
        OUT.mkdir(parents=True, exist_ok=True)
        with ProcessPoolExecutor(jobs) as ex:
            for f in as_completed([ex.submit(spans_one, it) for it in its]):
                r = f.result()
                if "error" in r:
                    print(r, flush=True)
        print(len(list(OUT.glob("*.json"))), "truth span files", flush=True)
    elif a[0] == "cluster":
        tag = a[1]
        (TP / f"{tag}-truth").mkdir(parents=True, exist_ok=True)
        runs = [it[2] for it in its if (TP / tag / f"{it[2]}.npz").exists() and (OUT / f"{it[2]}.json").exists()]
        runs.sort(key=lambda r: "n1000" in r)   # small runs first
        print(len(runs), "runs", flush=True)
        with ThreadPoolExecutor(jobs) as ex, (TP / f"{tag}-truth.jsonl").open("a") as log:
            for f in as_completed([ex.submit(cluster_one, (r, tag)) for r in runs]):
                r = f.result()
                log.write(json.dumps(r) + "\n")
                log.flush()
                print(json.dumps(r)[:300], flush=True)
