"""Cluster stored FlowBot model output (fb_driver_r.py .npz) at any radius without the model (note FB-2).
Runs under flowbot/.venv/bin/python -I. Replays FlowBot's own cluster() (siamese/cluster.py) per window in the stored
order, with the same arguments as predict_segment (max_iter 10 = CobottleneckDetector's default, n_voter 9, th) and
the same seed (random / numpy 0, set once per run as fb_driver.py does).

    python -I recluster.py <in.npz> <th> <out.json>      -> windows in fb_driver.py's form
"""
import json
import random
import sys

sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/quiclab/reports/paper-v1-2026-11-27/FB")
import fb_driver as F  # noqa: E402,F401  (FlowBot src on the path)
import numpy as np  # noqa: E402
from siamese.cluster import cluster  # noqa: E402


def main(npz, th, dst, max_iter=10, n_voter=9, all_btnk=False):
    """all_btnk: every flow treated as bottlenecked (flow_labels all -1), as FlowBot's cluster_update.py does
    (cluster_update.py:69-75, with max_iter 20 there); default: the stored stage-1 labels (detection path)."""
    random.seed(0)
    np.random.seed(0)
    d = np.load(npz)
    t, off, flow, z, fl = d["t"], d["off"], d["flow"], d["z"], d["fl"]
    W = []
    for i in range(len(t)):
        a, b = off[i], off[i + 1]
        fls = {int(f): (-1 if all_btnk else int(v)) for f, v in zip(flow[a:b], fl[a:b])}
        y, _, _ = cluster(z[a:b], max_iter=max_iter, n_voter=n_voter, th=th, flow_labels=fls)
        W.append([round(float(t[i]), 3), F.INTERVAL, [[int(f), int(v)] for f, v in zip(flow[a:b], y.tolist())]])
    with open(dst, "w") as fh:
        json.dump({"windows": W, "setting": {"recluster_of": npz, "model_th": th, "n_voter": n_voter, "max_iter": max_iter, "all_btnk": all_btnk}}, fh)


if __name__ == "__main__":
    a = sys.argv[1:]
    kw = {}
    if "--max-iter" in a:
        kw["max_iter"] = int(a[a.index("--max-iter") + 1])
    if "--n-voter" in a:
        kw["n_voter"] = int(a[a.index("--n-voter") + 1])
    kw["all_btnk"] = "--all-btnk" in a
    main(a[0], float(a[1]), a[2], **kw)
