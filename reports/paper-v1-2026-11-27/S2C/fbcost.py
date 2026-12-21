"""S2-C Task 2: FlowBot clustering time alone (no model run). Runs under flowbot/.venv/bin/python -I, one thread.
(1) the stored model output of the simulation-100 runs (FB/out-r04/*.npz): FlowBot's cluster() per window as
    predict_segment calls it (n_voter 9, max_iter 10, th 0.2), timed per window;
(2) the same call on vectors resampled from those stored outputs (16 values per flow, drawn with replacement from the
    stored bottlenecked flows' vectors) at the stage-1 bottlenecked counts measured at 100 / 300 / 1000 clients
    (median per window 36 / 112 / 368, FB-3), timed per window. Synthetic input of the right size, labelled as such.
    -> S2C/fbcost.json
"""
import glob
import json
import random
import sys
import time

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB")
import fb_driver as F  # noqa: E402,F401
import numpy as np  # noqa: E402
import torch  # noqa: E402
from siamese.cluster import cluster  # noqa: E402

torch.set_num_threads(1)
random.seed(0)
np.random.seed(0)
D = "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB/out-r04/"
res = {"stored": [], "synthetic": {}}
pool = []
for f in sorted(glob.glob(D + "sim-*.npz"))[:4]:
    d = np.load(f)
    t, off, flow, z, fl = d["t"], d["off"], d["flow"], d["z"], d["fl"]
    ts, nb = [], []
    for i in range(len(t)):
        a, b = off[i], off[i + 1]
        fls = {int(x): int(v) for x, v in zip(flow[a:b], fl[a:b])}
        pool += [z[j] for j in range(a, b) if fl[j] == -1]
        t0 = time.process_time()
        cluster(z[a:b], max_iter=10, n_voter=9, th=0.2, flow_labels=fls)
        ts.append(1000 * (time.process_time() - t0))
        nb.append(sum(1 for v in fls.values() if v == -1))
    res["stored"].append({"run": f.split("/")[-1], "windows": len(ts), "ms_p50": float(np.median(ts)), "ms_p90": float(np.percentile(ts, 90)),
                          "btnk_p50": float(np.median(nb))})
    print(res["stored"][-1], flush=True)
pool = np.array(pool)
rng = np.random.default_rng(0)
for n_flow, n_b in ((100, 36), (300, 112), (1000, 368)):
    ts = []
    for rep in range(20):
        z = pool[rng.integers(0, len(pool), n_flow)].astype(np.float32)
        fls = {i: (-1 if i < n_b else 10 ** 6 + i) for i in range(n_flow)}
        t0 = time.process_time()
        cluster(z, max_iter=10, n_voter=9, th=0.2, flow_labels=fls)
        ts.append(1000 * (time.process_time() - t0))
    res["synthetic"][str(n_flow)] = {"bottlenecked": n_b, "reps": 20, "ms_p50": float(np.median(ts)), "ms_p90": float(np.percentile(ts, 90))}
    print(n_flow, res["synthetic"][str(n_flow)], flush=True)
json.dump(res, open("/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/S2C/fbcost.json", "w"), indent=1)
