#!/usr/bin/env python3
"""FlowBot stage 1 in the simulation against the plan windows (user answer after S2-E). Reading of existing outputs only:
FB/out/<run>.v9.json (stage 1 per 1.5 s window), FB/out/<run>.clients, the event list's true leaves (S2-B items), the
plan windows (C8/c8.windows: grouping/windows.json, hop = the congested link) and the egress client sets
(cread.run_meta). Both clocks are run time (fb_export.py: run.t_mono_us; plan windows in run time).

    stage1_plan.py  -> FB/stage1-plan.csv + printed table

Per stage-1 window [t, t + 1.5] and true leaf (>= 2 clients, sub-ctrl out):
  'open on the path' = a plan window [s, e] on the leaf's own link or on a link above it (a hop whose client set holds the
  leaf) overlaps [t, t + 1.5]; value = share of the leaf's clients flagged bottlenecked. 'Leaf link' = the same with a
  window on the leaf's own link (the tightest hop holding the leaf).
Per window: 'no window on the path' = the clients of the run (sub-ctrl out) whose every hop has no plan window
overlapping [t, t + 1.5]; value = share of them flagged.
Reported per set: p50 / p90 over (window, leaf) pairs, and over windows; counts.
"""
import csv
import json
import pickle
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B"), str(P1 / "C8")]
import s2b  # noqa: E402
import c8  # noqa: E402
import cread  # noqa: E402


def one(sset, run, cache, path):
    d = pickle.loads(Path(cache).read_bytes())
    leaves = {n: set(m) for n, m in d["leaves"].items() if len(m) >= 2}
    egress = cread.run_meta(path)[4]
    W, _ = c8.windows(path, egress)
    hc = {e["hop"]: set(e["clients"]) for e in egress}
    leaf_hop = {n: min((h for h, c in hc.items() if m <= c), key=lambda h: len(hc[h])) for n, m in leaves.items()
                if any(m <= c for c in hc.values())}
    above = {n: {h for h, c in hc.items() if m <= c} for n, m in leaves.items()}
    cl = (P1 / "FB" / "out" / f"{run}.clients").read_text().split()
    st = json.loads((P1 / "FB" / "out" / f"{run}.v9.json").read_text())["stage1"]
    clients = [c for c in cl if not c.startswith("sub-ctrl")]
    client_hops = {c: {h for h, m in hc.items() if c in m} for c in clients}
    Wa = np.array([(s, e) for s, e, _h in W]) if W else np.zeros((0, 2))
    Wh = [h for _s, _e, h in W]
    path_open, leaf_open, off = [], [], []
    for t, flags in st:
        fl = {cl[f]: b for f, b in flags}
        ov = {Wh[i] for i in np.nonzero((Wa[:, 0] <= t + 1.5) & (Wa[:, 1] >= t))[0]} if len(Wa) else set()
        for n, m in leaves.items():
            share = np.mean([fl.get(c, 0) for c in m])
            if above[n] & ov:
                path_open.append(share)
            if n in leaf_hop and leaf_hop[n] in ov:
                leaf_open.append(share)
        free = [c for c in clients if not (client_hops[c] & ov)]
        if free:
            off.append(np.mean([fl.get(c, 0) for c in free]))
    return {"set": sset, "run": run, "windows": len(st), "path_open": path_open, "leaf_open": leaf_open, "off": off}


def main():
    rows = []
    for kind, (sset, det, run, cache, path) in s2b.items():
        if kind == "sim" and (P1 / "FB" / "out" / f"{run}.v9.json").exists():
            rows.append(one(sset, run, cache, path))
    groups = [("simulation 100 clients", lambda s: s == "simulation, 100 clients"),
              ("simulation 300 clients (dense)", lambda s: s == "simulation, 300 clients"),
              ("simulation C5 (1000)", lambda s: s.startswith("simulation, C5")),
              ("simulation 1000 (B6 + uneven)", lambda s: "1000 clients" in s)]
    q = lambda v: f"{np.percentile(v, 50):.3f} / {np.percentile(v, 90):.3f} (n {len(v)})" if v else "-"  # noqa: E731
    L = ["| set | runs | windows | flagged share of a leaf, window open on its path p50 / p90 | ... open on the leaf's own link | "
         "flagged share of clients with no window on their path p50 / p90 (per window) | mean open-path / mean no-window |",
         "|---|---|---|---|---|---|---|"]
    out = []
    for name, pred in groups:
        rs = [r for r in rows if pred(r["set"])]
        if not rs:
            continue
        po = [x for r in rs for x in r["path_open"]]
        lo = [x for r in rs for x in r["leaf_open"]]
        of = [x for r in rs for x in r["off"]]
        few = " (few runs)" if len(rs) < 3 else ""
        L.append(f"| {name}{few} | {len(rs)} | {sum(r['windows'] for r in rs)} | {q(po)} | {q(lo)} | {q(of)} | "
                 f"{np.mean(po) if po else float('nan'):.3f} / {np.mean(of) if of else float('nan'):.3f} |")
        out.append([name, len(rs), np.percentile(po, 50) if po else None, np.percentile(po, 90) if po else None,
                    np.percentile(lo, 50) if lo else None, np.percentile(of, 50) if of else None,
                    np.percentile(of, 90) if of else None, np.mean(po) if po else None, np.mean(of) if of else None])
    with open(HERE / "stage1-plan.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["set", "runs", "open path p50", "open path p90", "open leaf p50", "no window p50", "no window p90",
                    "open path mean", "no window mean"])
        w.writerows(out)
    print("\n".join(L))


if __name__ == "__main__":
    main()
