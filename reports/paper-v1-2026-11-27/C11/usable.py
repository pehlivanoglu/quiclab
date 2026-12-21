#!/usr/bin/env python3
"""C11 addition 2 (user note 2026-11-27): is the video usable in the 'together' runs? Report only, no cut-off chosen.

    usable.py rows [--jobs N]   -> C11/usable-rows.jsonl     (together 57 + 3 excluded, dev 77, held-out 107)

Per run, over the whole run [0, duration] (M):
  - leaf links: GT1 standing-queue episodes (truth/gt1.csv) on each true leaf's own egress hop (the smallest shaped
    egress holding the leaf): share of run time covered, and each episode's length;
  - clients: detector v3 alarm spans (alarm, end): share of run time the alarm is on, alarm onsets per minute;
  - frames (GT-H rule, scripts/gtq.py frame_table / deadline_misses, unchanged): a frame misses the 600 ms playout
    budget when it is not completely received by t_gen + 0.6 s (sender head drops count); a never-received frame
    counts only if t_gen + 0.6 lies before the end of the client's log. Share of late frames over the whole run and
    over frames generated inside congested time (a GT1 episode on any hop of the client's path).
v3 spans: emulation dev / held-out from the C1 re-run (scratchpad c9carry/carried.jsonl, equal to B rows for dev);
together runs from B/rows.jsonl (v3-x1) and C11/v3-extra.jsonl. Run folders read only.
"""
from __future__ import annotations

import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
sys.path[:0] = [str(HERE), str(P1 / "C"), str(REP / "npr-2026-11-17" / "incr" / "nprc"), str(REP / "npr-2026-11-17" / "incr"),
                str(REP.parent / "scripts"), str(REP)]
OUT = HERE / "usable-rows.jsonl"
CARRIED = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/c9carry/carried.jsonl")
BUDGET_S = 0.6


def union_len(iv, lo, hi):
    iv = sorted((max(lo, a), min(hi, b)) for a, b in iv if b > lo and a < hi)
    tot, cur = 0.0, None
    for a, b in iv:
        if cur is None or a > cur[1]:
            if cur:
                tot += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    return tot + (cur[1] - cur[0] if cur else 0.0)


def inside(t, iv):
    iv = sorted(iv)
    if not iv:
        return np.zeros(len(t), dtype=bool)
    s = np.array([a for a, _ in iv])
    e = np.array([b for _, b in iv])
    j = np.searchsorted(s, t, side="right") - 1
    ok = j >= 0
    out = np.zeros(len(t), dtype=bool)
    out[ok] = t[ok] <= np.maximum.accumulate(e)[j[ok]]
    return out


def items():
    import cread
    its = []
    sp = {}
    for ln in CARRIED.read_text().splitlines():
        r = json.loads(ln)
        sp[r["run"]] = r["spans"]
    for s, det, run, _c, path in cread.items():
        if det == "v3" and s in ("emulation", "emulation, held-out") and path:
            its.append({"set": "dev 77" if s == "emulation" else "held-out 107", "run": run, "path": path, "spans": sp.get(run)})
    B = {}
    for f in (P1 / "B" / "rows.jsonl", HERE / "v3-extra.jsonl"):
        for ln in f.read_text().splitlines():
            r = json.loads(ln)
            if "error" not in r:
                B[(r["campaign"], r["run"])] = r["spans"].get("v3-x1")
    for x in json.loads((HERE / "runs.json").read_text()):
        key = (Path(x["path"]).parent.name, x["run"])
        its.append({"set": "together" if x["valset"] != "excluded" else "together (valset excluded)", "run": x["name"],
                    "path": x["path"], "spans": B.get(key), "block": x["block"]})
    return its


def _row(it):
    import det_eval as d
    import gtq
    import cread
    import k5_contrib as K
    rd = Path(it["path"])
    before = K.folder_state(rd)
    dur, _r, hops, G, egress = cread.run_meta(str(rd))
    plan = json.loads((rd / "v3-plan.json").read_text())
    shaped = [e for e in egress if e["shaped"]]
    clients = sorted({c for e in egress for c in e["clients"]} - {"sub-ctrl"})
    leaf_hop = {}
    for c in clients:
        cand = [e for e in shaped if c in e["clients"]]
        if cand:
            leaf_hop[c] = min(cand, key=lambda e: len(e["clients"]))["hop"]
    leaves = sorted(set(leaf_hop.values()))
    leaf_share = {h: union_len(G.get(h, []), 0.0, dur) / dur for h in leaves}
    ep_len = [b - a for h in leaves for a, b in G.get(h, [])]
    run = d.Run(rd)
    cl = {}
    sp = it["spans"] or {}
    for c in clients:
        s = sp.get(c)
        on = union_len([(a, b) for a, b, *_ in s], 0.0, dur) / dur if s is not None else None
        ons = len(s) / (dur / 60) if s is not None else None
        fr = gtq.frame_table(run, c)
        late_all = late_in = n_all = n_in = None
        if len(fr):
            tg, tr = fr["t_gen"].to_numpy(float), fr["t_recv"].to_numpy(float)
            horizon = np.nanmax(tr) if np.isfinite(tr).any() else dur
            due = tg + BUDGET_S
            counted = ~np.isnan(tr) | (due <= horizon)
            miss = np.where(np.isnan(tr), due <= horizon, tr > due)
            cong = inside(tg, [iv for h in hops.get(c, []) for iv in G.get(h, [])])
            n_all, late_all = int(counted.sum()), int((miss & counted).sum())
            n_in, late_in = int((counted & cong).sum()), int((miss & counted & cong).sum())
        cl[c] = {"alarm_on": on, "onsets_per_min": ons, "frames": n_all, "late": late_all, "frames_cong": n_in, "late_cong": late_in}
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return {**{k: it[k] for k in ("set", "run", "path") if k in it}, "block": it.get("block"), "aqm": plan.get("aqm"),
            "duration": dur, "leaf_share": leaf_share, "episode_len": ep_len, "clients": cl, "has_gt1": bool(G),
            "has_spans": it["spans"] is not None}


def row_w(it):
    try:
        return _row(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"set": it["set"], "run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    if "--only" in a:
        its = [i for i in its if i["run"] in a[a.index("--only") + 1].split(",")]
    print(len(its), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=4) as p, open(a[a.index("--out") + 1] if "--out" in a else OUT, "w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, its), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if k % 25 == 0 or "error" in r:
                print(f"  {k}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)
