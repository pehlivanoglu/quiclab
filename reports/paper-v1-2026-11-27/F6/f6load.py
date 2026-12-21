#!/usr/bin/env python3
"""FREEZE-6 follow-up (answer FREEZE-6 item 3): the B4 cell "load U 0.85 / s065u085" (C1a calm runs at s 0.65,
U 0.85) next to the C1a calm runs at s 0.65 and U 0.50 / 0.70. Detector v3 at n = 6 (G 72; these runs are 30 fps, so
the 33 ms tick is the frame interval). Read only on run folders (folder state checked).

    f6load.py [--jobs N]   -> scratchpad f6/load-rows.jsonl ; f6load.py table -> F6/load-s065.md

Per corrected GT-L episode (GT3 source B with need_path, chains merged; onset >= 5 s) of every video flow (FLAG,
defined here): duration; highest frame delay above the base = max over the client's frames received in [a, b] of
(owd - the flow's minimum owd over the run), ms (clients/<sid>-frames.csv owd_us); median x1 (F1) and median running
sigma of F1 (d5ctrl history copy) over the episode's ticks; highest g in [a, b] as a share of h (code: h = G / 2);
alarm on at any tick of the episode (alarm-on); a frame generated in [a, b] missing 600 ms (gtq.deadline_misses).
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "D5"), str(HERE)]
import d5ctrl as C  # noqa: E402

G = 72.0
OUT = C.SCR.parent / "f6" / "load-rows.jsonl"


def items():
    sys.path.insert(0, str(P1.parent / "paper-v1-2026-11-26" / "G"))
    import calm as CM
    its = []
    for it in json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json")):
        if "-calm-s065u085-" in it["run"]:
            its.append({"run": it["run"], "path": it["path"], "cell": "s065u085"})
    for it in CM.items():
        for u in ("s065u050", "s065u070"):
            if f"-calm-{u}-" in it["run"] and it["src"] == "emulation":
                its.append({"run": it["run"], "path": it["path"], "cell": u})
    return its


def _one(it):
    import pandas as pd
    import det_eval as d
    import gt3
    import gtq
    import gtl_fix as FX
    import k5_contrib as K
    import r2
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    from runpath import resolve
    import bpass as B
    m = C.module()
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        fl = r2.flows(run)
        eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
        view = gt3.view_of(run, eb, lb, need_path=True)
        frames = {s: pd.read_csv(rd / "clients" / f"{s}-frames.csv") for s in run.subs}
        ft = {s: gtq.frame_table(run, s) for s in run.subs}
        fps = run.topology["publishers"][run.pub].get("fps", 30)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    out = {**it, "fps": fps, "duration": run.duration, "flows": {}}
    for s, df in fl.items():
        if s == "sub-ctrl" or s not in view:
            continue
        rr = m.run_cusum(df, V.LABEL, G, False)
        HV1 = rr["hist"][1]
        sd1 = np.maximum(np.sqrt(np.maximum(HV1, 0)), m.FLOORS["F1"])
        t = df.t.to_numpy()
        on = np.zeros(len(t), bool)
        for a, b, _o in s5.on_spans(rr, m.THETA_ON):
            on |= (t >= a) & (t <= b)
        E, _code = view[s]
        eps, _ab = FX.merge([(a, b) for a, b in E])
        fr = frames[s]
        fr_t = np.array([run.t_unix_us(v) for v in fr["send_us"]]) if len(fr) else np.array([])
        owd = fr["owd_us"].to_numpy(dtype=float) / 1000 if len(fr) else np.array([])
        base = float(np.nanmin(owd)) if len(owd) else np.nan
        tab = ft[s]
        rv = tab["t_recv"].dropna()
        horizon = min(run.duration - d.SHUTDOWN_S, float(rv.max())) if len(rv) else run.duration - d.SHUTDOWN_S
        tg = tab["t_gen"].to_numpy(dtype=float)
        rows = []
        for a, b in eps:
            if a < d.WARMUP_S:
                continue
            k = (t >= a) & (t <= b)
            fk = (fr_t >= a) & (fr_t <= b)
            miss = gtq.deadline_misses(tab[(tg >= a) & (tg <= b)], 0.6, horizon)
            rows.append({"dur": round(b - a, 3), "fd_max": float(np.nanmax(owd[fk]) - base) if fk.any() else None,
                         "x1": float(np.nanmedian(df.F1.to_numpy()[k])) if np.isfinite(df.F1.to_numpy()[k]).any() else None,
                         "sd1": float(np.nanmedian(sd1[k])) if np.isfinite(HV1[k]).any() else None,
                         "gmax_h": float(rr["G"][k].max() / (G / 2)) if k.any() else None, "on": bool(on[k].any()),
                         "miss600": int(len(miss))})
        out["flows"][s] = {"episodes": rows, "sd1_run": float(np.nanmedian(sd1[np.isfinite(HV1)])) if np.isfinite(HV1).any() else None}
    return out


def one(it):
    try:
        return _one(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def table():
    rows = [json.loads(x) for x in open(OUT) if x.strip()]
    bad = [r["run"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    pc = lambda v, q: float(np.percentile([x for x in v if x is not None], q)) if any(x is not None for x in v) else float("nan")  # noqa: E731
    L = [f"Runs read {len(rows)} (errors {len(bad)}{': ' + ', '.join(bad) if bad else ''}); fps {sorted({r['fps'] for r in rows})}.", "",
         "| cell (runs) | video flows | GT-L episodes | per flow-minute | duration p50 / p90 s | highest frame delay above base p50 / p90 ms | x1 in episode p50 ms | "
         "running sigma F1 in episode p50 ms (over the run) | highest g / h p50 / p90 | alarm on in the episode | episodes with a 600 ms miss |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for cellname in ("s065u050", "s065u070", "s065u085"):
        rs = [r for r in rows if r["cell"] == cellname]
        eps = [e for r in rs for f in r["flows"].values() for e in f["episodes"]]
        nfl = sum(len(r["flows"]) for r in rs)
        mins = sum((r["duration"] - 6) / 60 * len(r["flows"]) for r in rs)
        sdr = [f["sd1_run"] for r in rs for f in r["flows"].values()]
        if not rs:
            continue
        L.append(f"| {cellname} ({len(rs)}) | {nfl} | {len(eps)} | {len(eps) / mins:.2f} | {pc([e['dur'] for e in eps], 50):.2f} / {pc([e['dur'] for e in eps], 90):.2f} | "
                 f"{pc([e['fd_max'] for e in eps], 50):.1f} / {pc([e['fd_max'] for e in eps], 90):.1f} | {pc([e['x1'] for e in eps], 50):.2f} | "
                 f"{pc([e['sd1'] for e in eps], 50):.2f} ({pc(sdr, 50):.2f}) | {pc([e['gmax_h'] for e in eps], 50):.2f} / {pc([e['gmax_h'] for e in eps], 90):.2f} | "
                 f"{(sum(e['on'] for e in eps) / len(eps)) if eps else float('nan'):.3f} | {sum(e['miss600'] > 0 for e in eps)} |")
    (HERE / "load-s065.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "table":
        table()
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    print(len(its), "runs", [i["run"] for i in its], flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with Pool(jobs) as p, OUT.open("w") as fh:
        for r in p.imap_unordered(one, its):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(r["run"], r.get("error", ""), flush=True)
