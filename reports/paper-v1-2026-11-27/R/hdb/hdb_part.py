#!/usr/bin/env python3
"""HDBSCAN partitions of the client x event mark table, after every event (task 2026-12-15, R/hdb/hdb.md).
Runs in the separate environment analysis-cache/paper-v1-2026-11-27/hdb/venv (scikit-learn >= 1.3); needs only
numpy, scikit-learn and the standard library. Reads the event-list pickles that grouping_v2s.py reads (path list given
as input), writes one JSON per run under analysis-cache/.../hdb/parts/<set>/. Never writes into a run folder.

Method (fixed before any result, task text):
  table at event k: rows = clients with >= 1 mark 1 among events 0..k, columns = events 0..k, cells 1 / 0 / unknown
  (marks = (inside, outside, na) of the event list: inside 1, outside 0, na unknown);
  d(i, j) = 1 - |i=1 and j=1| / |(i=1 or j=1), both known|, d = 1 when the denominator is 0;
  sklearn.cluster.HDBSCAN(metric='precomputed', min_cluster_size=2), every other argument default;
  sensitivity: (a) min_samples=1, (b) cluster_selection_method='leaf', (d) allow_single_cluster=True (user, added after
  the first report). Recomputed from scratch after every event.
Output per event and variant: label per tabled client (-1 = noise); clients not in the table are 'not yet grouped'.

    hdb_part.py run --items ITEMS.jsonl --out DIR [--jobs J]
    hdb_part.py synth                       synthetic checks (3 groups of 4, 8, 20; 30 events)
    hdb_part.py show PICKLE                 table, distance summary and run-end partition of one run
"""
from __future__ import annotations

import json
import os
import pickle
import resource
import sys
import time
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import sklearn  # noqa: E402
from sklearn.cluster import HDBSCAN  # noqa: E402

VARIANTS = {"main": {}, "ms1": {"min_samples": 1}, "leaf": {"cluster_selection_method": "leaf"},
            "single": {"allow_single_cluster": True}}   # (d) added on the user's request 2026-12-15, after the first report


def tables(clients, marks):
    """I (1-cells) and K (known cells) as clients x events boolean matrices."""
    idx = {c: i for i, c in enumerate(clients)}
    n, e = len(clients), len(marks)
    I = np.zeros((n, e), bool)
    K = np.zeros((n, e), bool)
    for j, (ins, outs, _na) in enumerate(marks):
        for c in ins:
            if c in idx:
                I[idx[c], j] = K[idx[c], j] = True
        for c in outs:
            if c in idx:
                K[idx[c], j] = True
    return I, K


def distance(I, K):
    """Jaccard distance on the events where both cells are known (task formula)."""
    If, Kf = I.astype(np.float64), K.astype(np.float64)
    both1 = If @ If.T
    den = If @ Kf.T + Kf @ If.T - both1            # (i=1 and j known) + (i known and j=1) - (both 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        d = np.where(den > 0, 1.0 - both1 / np.where(den > 0, den, 1.0), 1.0)
    np.fill_diagonal(d, 0.0)
    return d


def cluster(d, kw):
    n = len(d)
    if n < 2:
        return np.full(n, -1)
    return HDBSCAN(metric="precomputed", min_cluster_size=2, **kw).fit(d).labels_


def run_events(clients, marks, variants=VARIANTS):
    I, K = tables(clients, marks)
    out = {v: [] for v in variants}
    cost = []
    for k in range(len(marks)):
        rows = np.flatnonzero(I[:, : k + 1].any(axis=1))
        a = time.perf_counter()
        d = distance(I[rows, : k + 1], K[rows, : k + 1])
        t_d = time.perf_counter() - a
        rec = {"event": k, "n": int(len(rows)), "events": k + 1, "dist_ms": 1000 * t_d}
        for v, kw in variants.items():
            a = time.perf_counter()
            lab = cluster(d, kw)
            rec[f"{v}_ms"] = 1000 * (time.perf_counter() - a)
            out[v].append({clients[r]: int(l) for r, l in zip(rows, lab)})
        cost.append(rec)
    return out, cost


def one(it):
    try:
        d = pickle.loads(Path(it["cache"]).read_bytes())
        t0 = time.time()
        parts, cost = run_events(d["clients"], d["marks"])
        res = {"run": it["run"], "set": it.get("set", ""), "clients": d["clients"], "n_events": len(d["marks"]),
               "parts": parts, "cost": cost, "wall_s": time.time() - t0,
               "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, "sklearn": sklearn.__version__}
        Path(it["out"]).write_text(json.dumps(res))
        return {"run": it["run"], "wall_s": round(res["wall_s"], 2), "peak_rss_mb": round(res["peak_rss_mb"])}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def run(items_file, out_dir, jobs, force=False):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    its = []
    for x in Path(items_file).read_text().splitlines():
        it = json.loads(x)
        it["out"] = str(out / f"{it['run']}.json")
        if force or not Path(it["out"]).exists():
            its.append(it)
    print(f"sklearn {sklearn.__version__}; {len(its)} runs to do", flush=True)
    with Pool(jobs, maxtasksperchild=1) as p:
        for k, r in enumerate(p.imap_unordered(one, its), 1):
            print(k, json.dumps(r)[:300], flush=True)


def synth():
    rng = np.random.default_rng(1)
    sizes = (4, 8, 20)
    clients = [f"g{g}c{i}" for g, s in enumerate(sizes) for i in range(s)]
    grp = np.array([g for g, s in enumerate(sizes) for _ in range(s)])
    E = 30
    ev_grp = np.arange(E) % 3                       # each event hits one group, 10 events per group
    I0 = grp[:, None] == ev_grp[None, :]
    res = {"sklearn": sklearn.__version__}
    cases = {}
    I1 = I0.copy()
    ones = np.argwhere(I1)
    flip = ones[rng.choice(len(ones), int(round(0.05 * len(ones))), replace=False)]
    I1[flip[:, 0], flip[:, 1]] = False
    unk = rng.random(I1.shape) < 0.20
    for name, I, K in (("perfect", I0, np.ones_like(I0)), ("5% of 1-cells flipped to 0", I1, np.ones_like(I1)),
                       ("5% flipped + 20% unknown", I1 & ~unk, ~unk)):
        marks = [({clients[i] for i in np.flatnonzero(I[:, j])}, {clients[i] for i in np.flatnonzero(K[:, j] & ~I[:, j])},
                  {clients[i] for i in np.flatnonzero(~K[:, j])}) for j in range(E)]
        parts, _ = run_events(clients, marks)
        r = {}
        for v in VARIANTS:
            end = parts[v][-1]
            found = {}
            for c, l in end.items():
                found.setdefault(l, []).append(c)
            groups = sorted((sorted(m) for l, m in found.items() if l >= 0), key=len)
            noise = sorted(found.get(-1, []))
            true = [sorted(c for c in clients if c.startswith(f"g{g}")) for g in range(3)]
            r[v] = {"groups_found": len(groups), "sizes": [len(g) for g in groups], "noise": len(noise),
                    "exact_true_groups": sum(t in groups for t in true),
                    "group_of_4_found": true[0] in groups}
        cases[name] = r
    res["cases"] = cases
    # 2-client group: groups of 2, 8, 20
    sizes2 = (2, 8, 20)
    cl2 = [f"g{g}c{i}" for g, s in enumerate(sizes2) for i in range(s)]
    grp2 = np.array([g for g, s in enumerate(sizes2) for _ in range(s)])
    I2 = grp2[:, None] == ev_grp[None, :]
    marks2 = [({cl2[i] for i in np.flatnonzero(I2[:, j])}, {cl2[i] for i in np.flatnonzero(~I2[:, j])}, set()) for j in range(E)]
    parts2, _ = run_events(cl2, marks2)
    res["two_client_group_perfect_marks"] = {v: sorted(c for c, l in parts2[v][-1].items()
                                                       if l >= 0 and l == parts2[v][-1]["g0c0"] and l == parts2[v][-1]["g0c1"]) or "not found"
                                             for v in VARIANTS}
    print(json.dumps(res, indent=1))
    return res


def show(pkl):
    d = pickle.loads(Path(pkl).read_bytes())
    cl, marks = d["clients"], d["marks"]
    I, K = tables(cl, marks)
    print("clients", len(cl), "events", len(marks))
    print("table (rows clients, columns events; 1 / . = 0 / ? = unknown):")
    for i, c in enumerate(cl):
        print(f"  {c:>10} " + "".join("1" if I[i, j] else ("." if K[i, j] else "?") for j in range(len(marks))))
    rows = np.flatnonzero(I.any(axis=1))
    dm = distance(I[rows], K[rows])
    iu = np.triu_indices(len(rows), 1)
    leaf_of = {c: n for n, m in d["leaves"].items() for c in m}
    same = np.array([leaf_of.get(cl[rows[a]]) == leaf_of.get(cl[rows[b]]) and leaf_of.get(cl[rows[a]]) is not None
                     for a, b in zip(*iu)])
    v = dm[iu]
    print("distance: all pairs p10/p50/p90", np.percentile(v, [10, 50, 90]).round(3),
          "| same true leaf mean", v[same].mean().round(3) if same.any() else "-",
          "| different leaf mean", v[~same].mean().round(3) if (~same).any() else "-")
    parts, _ = run_events(cl, marks)
    for vname in VARIANTS:
        end = parts[vname][-1]
        print(f"run end [{vname}]:", {c: end.get(c, "not yet") for c in cl})
    print("truth:", {n: sorted(m) for n, m in d["leaves"].items()})


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "run":
        run(a[a.index("--items") + 1], a[a.index("--out") + 1], int(a[a.index("--jobs") + 1]) if "--jobs" in a else 4,
            "--force" in a)
    elif a[0] == "synth":
        synth()
    else:
        show(a[1])
