#!/usr/bin/env python3
"""D4 version 3: false alarms on the calm runs (B2 list: 92 emulation + 17 simulation QUIC calm runs, 10 K6 gate calm
runs), both rules, corrected GT-L, levels n = 5 / reference / n = 6. Read only on run folders (folder state checked);
tick files from the existing caches or built in a scratchpad temp dir (b3.patch_ticks).

    d4calm3.py [--jobs N]   -> D4/calm3.jsonl

GT-L here = GT3 source B with need_path (as the step-B rows; bpass calm used gt3's default source), chains merged
(gtl_fix.merge). Per flow: starts >= warm-up; rule C false = starts outside [a - 1 s, b] of every episode in a CLEAR
cell; rule O false = starts outside [a - 1 s, b] of every episode; CLEAR time and time outside episodes after the
warm-up (to end - 1 s).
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
sys.path[:0] = [str(HERE), str(HERE.parent / "B"), str(HERE.parents[1] / "scoring-audit-2026-11-19"),
                str(HERE.parents[1] / "k5-contrib-2026-11-19"), str(HERE.parents[1])]
import bpass as B  # noqa: E402

LEVELS = {"v3-n5": 60.0, "v3-x1": None, "v3-n6": 72.0}


def _one(it):
    import det_eval as d
    import gt3
    import gtl_fix as FX
    import k5_contrib as K
    import r2
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    import stepb_report as S
    from runpath import resolve
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    out = {k: it[k] for k in ("run", "campaign", "src")}
    out["aqm"] = it.get("aqm")
    out["flows"] = {}
    try:
        B.b3.patch_ticks(tmp)
        r2._setup()
        V.setup()
        run = d.Run(rd)
        fl = r2.flows(run)
        eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
        view = gt3.view_of(run, eb, lb, need_path=True)
        lo_t, hi_t = S.WARM, run.duration - S.SHUT
        for s, df in fl.items():
            if s not in view:
                continue
            E, code = view[s]
            eps, absorbed = FX.merge([(a, b) for a, b in E])
            n = len(code)
            inep = np.zeros(n, bool)
            for a, b in eps:
                if a >= S.WARM:
                    inep[int(a / S.GRID):int(b / S.GRID) + 1] = True
            lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
            iv = [(a - S.PRE, b) for a, b in eps if a >= S.WARM]
            row = {"ctrl": s == "sub-ctrl", "rate": run.topology["subscribers"][s]["rate_kbps"],
                   "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S),
                   "clear_s": float((code[lo_k:hi_k] == S.CLEAR).sum()) * S.GRID, "out_s": float((~inep[lo_k:hi_k]).sum()) * S.GRID,
                   "ep": sum(1 for a, b in eps if a >= S.WARM), "ep_old": sum(1 for a, b in E if a >= S.WARM), "absorbed": absorbed}
            for name, G in LEVELS.items():
                r = s3.run_cusum(df, V.LABEL, G if G else V.G_REF, False)
                st = [a for a, b, o in B.triples(r, run.duration) if a >= S.WARM]
                outside = [x for x in st if not any(lo <= x <= hi for lo, hi in iv)]
                fc = sum(1 for x in outside if code[min(n - 1, int(x / S.GRID))] == S.CLEAR)
                row[name] = [len(st), fc, len(outside)]
            out["flows"][s] = row
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return out


def one(it):
    try:
        return _one(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "src": it["src"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = B.calm_items()
    if "--only" in a:
        its = its[:int(a[a.index("--only") + 1])]
    with Pool(jobs, maxtasksperchild=4) as p, (HERE / ("calm3.jsonl" if "--only" not in a else "calm3-test.jsonl")).open("w") as fh:
        for i, r in enumerate(p.imap_unordered(one, its), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)
