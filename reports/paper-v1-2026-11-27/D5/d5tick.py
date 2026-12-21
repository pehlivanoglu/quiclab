#!/usr/bin/env python3
"""D5 Part 2: detector v3 with a fixed 33 ms interval on the 15 / 60 fps cells (8 + 8 runs), and two 30 fps siblings
as an identity check (frame interval round(1/30, 3) = 0.033 s). Read only on run folders (folder state checked).

    d5tick.py spans [--jobs N]   -> D5/tick33-rows.jsonl
    d5tick.py score [--jobs N]   -> scratchpad d5/rows-tick33.jsonl (D4 v3 scoring, d4score3, on these spans)

Variants (n5 = G 60, n6 = G 72):
  t33       tick 0.033 s, empty ticks by the existing step1 rule (F1 / P_min carried for H_HOLD = 2 ticks, then no-data)
  t33e      as t33, but a tick without an ACK is treated as no-data (g held, no statistics update): an empty interval
            adds nothing to g (the note's second variant; done for every frame rate, reported at 15 fps)
Per flow and variant t33 (FLAG, defined here): ticks after warm-up, empty, carried (no ACK, has data), no-data;
per alarm (start >= warm-up): positive increments of g in the excursion before the alarm (from the last g = 0 to the
alarm tick), total and the part on carried ticks.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "D4"), str(P1 / "B")]
import bpass as B  # noqa: E402
import d4tick as T4  # noqa: E402

LEVELS = {"n5": 60.0, "n6": 72.0}
SIB_CHECK = ("v4-A2-sburst-def-pfifo-r1", "v4-A2-sburst-def-codel-r1")


def items():
    its = [rd for rd, g in B.items() if g and ("fps15" in rd.name or "fps60" in rd.name)]
    its += [rd for rd, g in B.items() if g and rd.name in SIB_CHECK]
    return its


def carried_share(r, carried, t, warm):
    G = np.asarray(r["G"])
    out = []
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    for a, _b, _o in s5.on_spans(r, s3.THETA_ON):
        if a < warm:
            continue
        k1 = min(int(np.searchsorted(t, a)), len(G) - 1)
        zero = np.flatnonzero(G[:k1] == 0)
        k0 = int(zero[-1]) if len(zero) else 0
        inc = np.diff(G[k0:k1 + 1])
        pos = np.clip(inc, 0, None)
        cm = carried[k0 + 1:k1 + 1]
        out.append([round(float(pos.sum()), 3), round(float(pos[cm].sum()), 3)])
    return out


def _worker(rd):
    import det_eval as d
    import k5_contrib as K
    import r2
    import shadow_v2_step1 as s1
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    t0 = time.time()
    out = {"run": rd.name, "campaign": rd.parent.name, "spans": {}, "ticks": {}, "carried_g": {}}
    try:
        r2._setup()
        V.setup()
        run = d.Run(rd)
        dd, how = T4.dump_dir(run, tmp)
        out["dump"], out["frame_T"] = how, s1.tick_s(run)
        for s in run.subs:
            rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
            f = tmp / f"t33-{s}.csv"
            s1.ticks_for(run, s, dd, np.zeros(1, dtype=int), rate, 0.033).to_csv(f, index=False)
            df = s3.load_flow(f)
            f.unlink()
            t = df.t.to_numpy()
            k = t >= d.WARMUP_S
            acks = df.acks.to_numpy()
            nod = df.no_data.to_numpy().astype(bool)
            carried = (acks == 0) & ~nod
            out["ticks"][s] = {"T": 0.033, "n": int(k.sum()), "empty": int(((acks == 0) & k).sum()), "carried": int((carried & k).sum()),
                               "no_data": int((nod & k).sum())}
            dfe = df.copy()
            dfe.loc[acks == 0, "no_data"] = True
            for lv, G in LEVELS.items():
                r = s3.run_cusum(df, V.LABEL, G, False)
                out["spans"].setdefault(f"t33-{lv}", {})[s] = B.triples(r, run.duration)
                out["carried_g"].setdefault(lv, {})[s] = carried_share(r, carried, t, d.WARMUP_S)
                re = s3.run_cusum(dfe, V.LABEL, G, False)
                out["spans"].setdefault(f"t33e-{lv}", {})[s] = B.triples(re, run.duration)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    out["cpu_s"] = round(time.time() - t0, 1)
    return out


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def score(jobs):
    import d4score as D
    import d4score3 as X
    dets = ("t33-n5", "t33-n6", "t33e-n5", "t33e-n6")
    orig = D.spans

    def spans():
        S = orig()
        for x in open(HERE / "tick33-rows.jsonl"):
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                S.setdefault(r["run"], {}).update({k: v for k, v in r["spans"].items() if k in dets})
        return S
    D.spans = spans
    D.TICKDETS = X.TICKDETS = dets
    import b3
    keep = {json.loads(x)["run"] for x in open(HERE / "tick33-rows.jsonl") if x.strip() and '"error"' not in x[:300]}
    lines = [x for x in open(b3.STEPB) if x.strip() and '"error"' not in x[:300] and x[9:x.index('"', 9)] in keep]
    out = X.SCR.parent / "d5" / "rows-tick33.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with Pool(jobs, initializer=X.init, initargs=(True,), maxtasksperchild=40) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(X.row_w, lines), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(k, r["run"], r.get("error", ""), flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "spans":
        its = items()
        print(len(its), "runs", flush=True)
        with Pool(jobs, maxtasksperchild=4) as p, (HERE / "tick33-rows.jsonl").open("w") as fh:
            for i, r in enumerate(p.imap_unordered(worker, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                print(f"  {i}/{len(its)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)
    elif a[0] == "score":
        score(jobs)
