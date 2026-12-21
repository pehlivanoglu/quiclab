#!/usr/bin/env python3
"""FREEZE-6 alarm spans: the frozen detector scripts/shadow_v3_n6.py (G 72, fixed 33 ms tick) and its variants at the
same level and tick. Read only on run folders (folder state checked); tick files from the existing caches (frame
interval 0.033 s) or built at 0.033 s from the OWD dump in a scratchpad temp dir.

    f6pass.py rows [--jobs N]   runs of B/bpass.items() (546 step-B, 66 K6, 239 B4) without CAKE and the S2/A1 removed
                                runs                                                      -> F6/rows.jsonl
    f6pass.py calm [--jobs N]   B2 calm runs + K6 gate calm runs (CAKE out)               -> F6/calm.jsonl

Detectors (all G = 72, tick 0.033 s):
  n6        shadow_v3_n6.episodes(run) itself (tick_files replaced so that nothing is written into a run folder)
  noF2 / noF1 / noloss / const   B/bpass.py's variants (without slope; without queueing delay; loss term off;
            loss term off plus a constant -2 per scored tick), at G = 72 instead of a multiple of 67.7
  nomask    v3 with the BBR phase masks off (df.masked = False, as r2.cusum(masks=False))
  cap2h / cap8h   v3 with the cap on g at G (2 h) and 4 G (8 h) instead of 2 G (4 h); paper scale h = G / 4.
            In-memory copy of shadow_v2_step3.py with line 186 'cap = 2 * g_ref' changed; nothing else.
Check (done in the FREEZE-6 report, not here): n6 against D4/rows.jsonl 'v3-n6' (30 fps runs) and
D5/tick33-rows.jsonl 't33-n6' (15 / 60 fps runs).
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
import time
import types
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
Q = HERE.parents[2]
sys.path[:0] = [str(P1 / "B"), str(P1 / "D4"), str(P1 / "D5"), str(REP / "scoring-audit-2026-11-19"), str(REP / "k5-contrib-2026-11-19"),
                str(REP), str(Q / "scripts")]
import bpass as B  # noqa: E402

G = 72.0
DETS = ("n6", "noF2", "noF1", "noloss", "const", "nomask", "cap2h", "cap8h")
_M = {}


def capmod(mult):
    if mult in _M:
        return _M[mult]
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    V.setup()
    src = (Q / "scripts" / "shadow_v2_step3.py").read_text()
    a = "    cap = 2 * g_ref if g_ref else math.inf\n"
    assert src.count(a) == 1
    m = types.ModuleType(f"s3_cap{mult}")
    m.__file__ = str(Q / "scripts" / "shadow_v2_step3.py")
    exec(compile(src.replace(a, f"    cap = {mult} * g_ref if g_ref else math.inf\n"), m.__name__, "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    _M[mult] = m
    return m


def removed():
    return {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}


def tick_frames(run, tmp):
    """{flow: tick DataFrame at 0.033 s} without writing into the run folder; also patches shadow_v3_n6.tick_files."""
    import shadow_v2_step1 as s1
    import shadow_v2_step3 as s3
    import shadow_v2_frozen as fz
    import shadow_v3_n6 as N6
    import d4tick as T4
    if abs(s1.tick_s(run) - N6.TICK_S) < 1e-9:
        files = fz.tick_files(run, "OWD")          # b3.patch_ticks: caches or tmp
        how = "frozen tick files"
    else:
        dd, how = T4.dump_dir(run, tmp)
        out = tmp / "ticks-33ms-owd"
        out.mkdir(parents=True, exist_ok=True)
        files = {}
        for s in run.subs:
            rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
            files[s] = out / f"{s}.csv"
            s1.ticks_for(run, s, dd, np.zeros(1, dtype=int), rate, N6.TICK_S).to_csv(files[s], index=False)
        how = f"built at 33 ms ({how} dump)"
    N6.tick_files = lambda r, _f=files: _f
    return {s: s3.load_flow(f) for s, f in files.items()}, how


def spans_of(run, fl):
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    import shadow_v3_n6 as N6
    out = {}
    ep = N6.episodes(run)
    f = lambda x: round(float(run.duration if x == float("inf") else x), 4)  # noqa: E731
    out["n6"] = {s: [(f(a), f(b), f(o)) for a, b, o in v] for s, v in ep.items()}
    for name, kind in (("noF2", "noF2"), ("noF1", "noF1"), ("noloss", "noloss"), ("const", "const")):
        out[name] = {s: B.triples(B.module().run_cusum(df, B.LAB[kind], G, False), run.duration) for s, df in fl.items()}
    V.setup()
    nm = {}
    for s, df in fl.items():
        d2 = df.copy()
        d2["masked"] = False
        nm[s] = B.triples(s3.run_cusum(d2, V.LABEL, G, False), run.duration)
    out["nomask"] = nm
    for name, mult in (("cap2h", 1), ("cap8h", 4)):
        m = capmod(mult)
        out[name] = {s: [(round(float(run.duration if a == float("inf") else a), 4), round(float(run.duration if b == float("inf") else b), 4),
                          round(float(run.duration if o == float("inf") else o), 4)) for a, b, o in s5.on_spans(m.run_cusum(df, V.LABEL, G, False), m.THETA_ON)]
                     for s, df in fl.items()}
    return out


def _worker(rd):
    import det_eval as d
    import k5_contrib as K
    import r2
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    t0 = time.time()
    try:
        B.b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        fl, how = tick_frames(run, tmp)
        sp = spans_of(run, fl)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    sp = json.loads(json.dumps(sp))
    return {"run": rd.name, "campaign": rd.parent.name, "ticks": how, "spans": sp, "cpu_s": round(time.time() - t0, 1)}


def worker(rd):
    try:
        return _worker(rd)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def items():
    rm = removed()
    out = []
    for rd, _g in B.items():
        if rd.name in rm or "-cake-" in rd.name:
            continue
        out.append(rd)
    return out


# ---------------------------------------------------------------------------------------------- calm
def _calm(it):
    import det_eval as d
    import gt3
    import gtl_fix as FX
    import k5_contrib as K
    import r2
    import stepb_report as S
    from runpath import resolve
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    out = {k: it[k] for k in ("run", "campaign", "src")}
    out["aqm"], out["flows"] = it.get("aqm"), {}
    try:
        B.b3.patch_ticks(tmp)
        r2._setup()
        run = d.Run(rd)
        fl, how = tick_frames(run, tmp)
        sp = spans_of(run, fl)
        eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
        view = gt3.view_of(run, eb, lb, need_path=True)
        lo_t, hi_t = S.WARM, run.duration - S.SHUT
        for s in fl:
            if s not in view:
                continue
            E, code = view[s]
            eps, _ab = FX.merge([(a, b) for a, b in E])
            n = len(code)
            inep = np.zeros(n, bool)
            for a, b in eps:
                if a >= S.WARM:
                    inep[int(a / S.GRID):int(b / S.GRID) + 1] = True
            lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
            iv = [(a - S.PRE, b) for a, b in eps if a >= S.WARM]
            row = {"ctrl": s == "sub-ctrl", "wall_s": max(0.0, run.duration - d.WARMUP_S - d.SHUTDOWN_S),
                   "clear_s": float((code[lo_k:hi_k] == S.CLEAR).sum()) * S.GRID, "out_s": float((~inep[lo_k:hi_k]).sum()) * S.GRID}
            for name in DETS:
                st = [a for a, b, o in sp[name][s] if a >= S.WARM]
                outside = [x for x in st if not any(lo <= x <= hi for lo, hi in iv)]
                row[name] = [len(st), sum(1 for x in outside if code[min(n - 1, int(x / S.GRID))] == S.CLEAR), len(outside)]
            out["flows"][s] = row
        out["ticks"] = how
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError(f"run folder changed: {rd}")
    return out


def calm_w(it):
    try:
        return _calm(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "src": it["src"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "rows":
        its = items()
        if "--only" in a:
            keep = set(a[a.index("--only") + 1].split(","))
            its = [i for i in its if i.name in keep]
        out = HERE / ("rows.jsonl" if "--only" not in a else "rows-test.jsonl")
        print(len(its), "runs", flush=True)
        with Pool(jobs, maxtasksperchild=4) as p, out.open("w") as fh:
            for i, r in enumerate(p.imap_unordered(worker, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                print(f"  {i}/{len(its)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)
    elif a[0] == "calm":
        its = [it for it in B.calm_items() if it.get("aqm") != "cake" and it["run"] not in removed()]
        with Pool(jobs, maxtasksperchild=4) as p, (HERE / "calm.jsonl").open("w") as fh:
            for i, r in enumerate(p.imap_unordered(calm_w, its), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                print(f"  {i}/{len(its)} {r['run']} {r.get('error', '')}", flush=True)
