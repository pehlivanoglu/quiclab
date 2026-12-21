#!/usr/bin/env python3
"""D4 Part 6: detector v3 with a fixed measurement interval (tick) instead of the frame interval, on the frame-rate
cells only. Read only on run folders (folder state checked); tick files are built in memory / a scratchpad temp dir.

    d4tick.py rows [--jobs N]   -> D4/tick-rows.jsonl

The only change: shadow_v2_step1.ticks_for(..., T) gets T = 0.025 or 0.050 s instead of tick_s(run) = round(1/fps, 3).
Everything else follows from the tick frame as the frozen code already does (step3 reads T from the frame: warm-up,
LAG, EWMA, loss window are in seconds; W_G = 2 and H_HOLD = 2 are in ticks; the level G is per tick).
Empty interval (no ACK in the tick): the existing step1 rule is kept: the last min RTT (F1) and P_min are carried for
up to H_HOLD = 2 ticks; after that the tick is no_data, and run_cusum holds g and updates nothing (step3 line 'masked
or no-data tick: s = 0, G held').
Per run the frame-interval ticks are rebuilt the same way and their spans checked against B's v3-x1 (must be equal).
Counts per flow (FLAG, defined here), over ticks with t >= warm-up: ticks, ticks without an ACK (empty), no_data
ticks, frames sent per tick (sender frames log, send_us) -> median.
Runs: M5 fps15 / fps60 (v3 + v4, 8 each) and the 30 fps siblings v3-C2-sburst-s030u070 and v4-A2-sburst-def, pfifo
and codel (14).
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
sys.path[:0] = [str(HERE.parent / "B"), str(HERE)]
import bpass as B  # noqa: E402

TICKS = {"t25": 0.025, "t50": 0.050}
LEVELS = {"n5": 60.0, "n6": 72.0}
SIB = ("v3-C2-sburst-s030u070-pfifo", "v3-C2-sburst-s030u070-codel", "v4-A2-sburst-def-pfifo", "v4-A2-sburst-def-codel")


def cell(run):
    return run.rsplit("-r", 1)[0]


def fps_group(run):
    return "15" if "fps15" in run else "60" if "fps60" in run else "30" if cell(run) in SIB else None


def dump_dir(run, tmp):
    import det_eval as d
    import owd_mode
    cands = [run.path / "shadow-v2"] + [c / run.path.parent.name / run.path.name / "shadow-v2" for c in B.b3.CACHES]
    for base in cands:
        dd = base / "v1-samples-owd"
        if all((dd / f"{s}.csv").exists() for s in run.subs):
            return dd, "found"
    dd = tmp / "shadow-v2" / "v1-samples-owd"
    with tempfile.TemporaryDirectory(dir=tmp) as t:
        acks = {s: owd_mode.owd_acks(run, s, Path(t)) for s in run.subs}
        d.replay(run, d.TUNED, samples_to=dd, acks=acks, grouping="none")
    return dd, "built"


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
    out = {"run": rd.name, "campaign": rd.parent.name, "spans": {}, "ticks": {}}
    try:
        r2._setup()
        V.setup()
        run = d.Run(rd)
        dd, how = dump_dir(run, tmp)
        out["dump"] = how
        Tf = s1.tick_s(run)
        out["frame_T"] = Tf
        for name, T in (("frame", Tf), *TICKS.items()):
            for s in run.subs:
                rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
                f = tmp / f"{name}-{s}.csv"
                s1.ticks_for(run, s, dd, np.zeros(1, dtype=int), rate, T).to_csv(f, index=False)
                df = s3.load_flow(f)
                f.unlink()
                k = df.t.to_numpy() >= d.WARMUP_S
                kf = __import__("pandas").read_csv(run.sender_file(s, "frames"))
                ft = np.array([run.t_unix_us(x) for x in kf["send_us"]])
                fr = np.bincount(np.clip(np.searchsorted(df.t.to_numpy(), ft, side="left"), 0, len(df) - 1), minlength=len(df))
                out["ticks"].setdefault(name, {})[s] = {"T": T, "n": int(k.sum()), "empty": int(((df.acks.to_numpy() == 0) & k).sum()),
                                                         "no_data": int((df.no_data.to_numpy() & k).sum()),
                                                         "frames_p50": float(np.median(fr[k])) if k.any() else None}
                levels = {"x1": V.G_REF} if name == "frame" else {}
                if name == "frame":
                    levels.update(LEVELS)
                else:
                    levels = dict(LEVELS)
                for lv, G in levels.items():
                    r = s3.run_cusum(df, V.LABEL, G, False)
                    out["spans"].setdefault(f"{name}-{lv}", {})[s] = B.triples(r, run.duration)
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
        return {"run": rd.name, "campaign": rd.parent.name, "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def items():
    return [rd for rd, g in B.items() if g and fps_group(rd.name)]


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    if "--only" in a:
        its = [i for i in its if i.name in a[a.index("--only") + 1].split(",")]
    out = HERE / ("tick-rows.jsonl" if "--only" not in a else "tick-test.jsonl")
    print(len(its), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=4) as p, out.open("w") as fh:
        for i, r in enumerate(p.imap_unordered(worker, its), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(f"  {i}/{len(its)} {r['run']} {r.get('cpu_s', r.get('error'))}", flush=True)
