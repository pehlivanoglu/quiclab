#!/usr/bin/env python3
"""D5 Part 3: the join runs (types sjoin, hjoin) of the main list, detector v3 at the reference level. Read only.

    d5join.py [--jobs N]   -> scratchpad d5/join-rows.jsonl

Per run and join stimulus (v3-stimuli.csv rows of kind 'join': start, end, hop) and per flow whose path crosses that
hop, in 1 s bins of time since the join start, -5 .. +60 s (FLAG, defined here): median x1, running mean and sigma
of F1 (d5ctrl's history copy), share of ticks with the alarm on, share inside a corrected GT-L episode, share with a
GT1 episode on the hop, median queueing delay on the hop (router metrics), alarm starts and their class (TP = in
[a - 1 s, b] of a corrected GT-L episode; FA_C = else in a CLEAR cell; AMB / NODATA / other by the label cell).
Per flow: share of time (after warm-up) with the alarm on. Per join: GT1 on the hop at the join start (already
congested), GT-L episode of the flow active at the join start.
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import d5ctrl as C  # noqa: E402

BINS = np.arange(-5, 61)


def _row(line):
    import stepb_report as S
    import det_eval as d
    import gt1 as GT1
    import gtl_fix as FX
    import k5_contrib as K
    import r2
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    from runpath import resolve
    import bpass as B
    m = C.module()
    r = json.loads(line)
    S.prep(r)
    rd = resolve(str(C.Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        fl = r2.flows(run)
        G1 = defaultdict(list)
        for x in csv.DictReader(open(rd / "truth" / "gt1.csv")):
            G1[x["hop"]].append((float(x["start_s"]), float(x["end_s"])))
        joins = [(float(x["start"]), float(x["end"]), x["hop"], x["cell"]) for x in csv.DictReader(open(rd / "v3-stimuli.csv")) if x["kind"] == "join"]
        caps = d.capacity_series(run)
        eg = {f"{h[0]}->{h[1]}": GT1.load_samples(run, p)[:2] for h, p in GT1.router_egresses(run)}
        paths = {s: [f"{a}->{b}" for a, b in d.path_hops(run, run.pub, s)] for s in run.subs}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    out = {"run": r["run"], "type": r["type"], "aqm": r["aqm"], "joins": [list(j) for j in joins], "flows": {}}
    for s, df in fl.items():
        rr = m.run_cusum(df, V.LABEL, V.G_REF, False)
        HM1, HV1 = rr["hist"][0], rr["hist"][1]
        sd1 = np.maximum(np.sqrt(np.maximum(HV1, 0)), m.FLOORS["F1"])
        t = df.t.to_numpy()
        on = np.zeros(len(t), bool)
        sp = s5.on_spans(rr, m.THETA_ON)
        for a, b, _o in sp:
            on |= (t >= a) & (t <= b)
        starts = [a for a, b, o in sp if a >= S.WARM]
        f = r["flows"].get(s)
        eps = FX.merge(f["gtl"])[0] if f else []
        code = f["_code"] if f else None
        inep = np.zeros(len(t), bool)
        for a, b in eps:
            inep |= (t >= a) & (t <= b)
        k_lo = t >= S.WARM
        fo = {"on_share": float(on[k_lo].mean()), "starts": len(starts), "joins": []}
        for j0, j1, hop, cell in joins:
            if hop not in paths[s]:
                continue
            g1on = np.zeros(len(t), bool)
            for a, b in G1.get(hop, []):
                g1on |= (t >= a) & (t <= b)
            qt, qb = eg.get(hop, (np.array([]), np.array([])))
            cap = [bw for t0_, bw in caps.get(tuple(hop.split("->")), [(0, np.inf)])][0]
            rel = t - j0
            rows = []
            for bk in BINS:
                sel = (rel >= bk) & (rel < bk + 1)
                if not sel.any():
                    continue
                qsel = (qt - j0 >= bk) & (qt - j0 < bk + 1)
                rows.append([int(bk), float(np.nanmedian(df.F1.to_numpy()[sel])) if np.isfinite(df.F1.to_numpy()[sel]).any() else None,
                             float(np.nanmedian(HM1[sel])) if np.isfinite(HM1[sel]).any() else None,
                             float(np.nanmedian(sd1[sel])) if np.isfinite(HV1[sel]).any() else None,
                             float(on[sel].mean()), float(inep[sel].mean()), float(g1on[sel].mean()),
                             float(np.median(qb[qsel]) * 8 / (cap * 1e6) * 1000) if qsel.any() and np.isfinite(cap) else None])
            st = []
            for a in starts:
                if -5 <= a - j0 < 60:
                    if any(e0 - S.PRE <= a <= e1 for e0, e1 in eps if e0 >= S.WARM):
                        c = "TP"
                    else:
                        cc = int(code[min(len(code) - 1, int(a / S.GRID))]) if code is not None else None
                        c = {S.CLEAR: "FA_C", S.AMB: "AMB", S.NODATA: "NODATA"}.get(cc, "other")
                    st.append([round(a - j0, 3), c])
            k0 = int(np.searchsorted(t, j0))
            fo["joins"].append({"start": j0, "end": j1, "hop": hop, "cell": cell, "bins": rows, "starts": st,
                                "g1_at_start": bool(g1on[min(k0, len(t) - 1)]), "gtl_at_start": bool(inep[min(k0, len(t) - 1)]),
                                "on_at_start": bool(on[min(k0, len(t) - 1)])})
        out["flows"][s] = fo
    return out


def row_w(line):
    try:
        return _row(line)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line)["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    ls = [x for x in C.lines() if '"type": "sjoin"' in x[:600] or '"type": "hjoin"' in x[:600]]
    print(len(ls), "runs", flush=True)
    C.SCR.mkdir(parents=True, exist_ok=True)
    with Pool(jobs, maxtasksperchild=10) as p, (C.SCR / "join-rows.jsonl").open("w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(k, r["run"], r.get("error", ""), flush=True)
