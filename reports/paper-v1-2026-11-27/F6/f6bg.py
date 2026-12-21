#!/usr/bin/env python3
"""NOTE F6-BG step 1: does the frame delay of the s065 GT-L episodes wait at the sender? The 12 calm runs of
F6/load-s065.md only. Read only on run folders (folder state checked).

    f6bg.py [--jobs N]          -> scratchpad f6/bg-rows.jsonl ; f6bg.py table  -> F6/bg-step1.md
    f6bg.py step2 [--jobs N]    -> scratchpad f6/bg2-rows.jsonl ; f6bg.py table2 -> F6/bg-step2.md

Step 2 (only because step 1 shows a backlog): the backlog-growth signal F3 of the frozen Shadow v2 detector
(scripts/shadow_v2_step3.py:197, :359; scripts/shadow_v2_step1.py:129, :141) added back into the sum exactly as in the
frozen v2 label "fuse d: s1+s2+s3+sL" (scripts/shadow_v2_frozen.py:29), with the frozen OWD F3 floor 0.004279
(scripts/shadow_v2_frozen.py:35); everything else is detector v3 at n = 6 (gate level+cap, hold, 33 ms tick). In-memory
only: an exec copy of shadow_v2_step3.py that also returns z(F3) and F3 per tick (the D5 d5ctrl pattern), and a label
registered in that copy. Rows: frozen v3 n = 6 (G 72); v3 + F3 at G 72; v3 + F3 at G 96.

Sources (publishers/pub/<sid>-*.csv, written by qvideo/src/Server.cpp):
  frames.csv  send_us = frame produced, write_us = frame handed from the app frame queue to QUIC (Server.cpp:511-513)
  owd.csv     per 5 ms send-time bin of the sender's packets: t_us (bin start, unix), owd_min/mean/max_us (packet
              one-way delay, from the receiver's ACK timestamps)
  cc.csv      every 50 ms: queue_bytes / queue_age_us (app frame queue), quic_unsent_bytes (written to QUIC, not yet
              sent), backlog_bytes = queue_bytes + quic_unsent_bytes (Server.cpp:524-527)
  clients/<sid>-frames.csv  recv_us (frame complete at the client), owd_us = recv_us - send_us

Split per frame received (FLAG, defined here):
  network part  = OWD of the frame's last packet: the latest send bin with bin start + owd_max <= recv_us (+ 1 ms),
                  its owd_max; above base = minus the flow's minimum packet OWD over the run
  sender part   = frame OWD above the flow's minimum frame OWD - network part above base  (= app queue wait +
                  time in QUIC before the last packet left: cwnd / pacing / frame serialisation)
  app queue     = write_us - send_us (exact, frame log)
Backlog in vs outside the episodes: cc.csv samples in [a, b] of a GT-L episode against samples after the warm-up,
before the shutdown, outside every episode of that flow; frames waiting in the app queue = frames with
send_us <= t < write_us at the sample time.
Episodes: corrected GT-L as in f6load.py (GT3 source B, need_path, chains merged, onset >= warm-up), video flows only.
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
sys.path.insert(0, str(HERE))
import f6load as L  # noqa: E402

OUT = L.OUT.parent / "bg-rows.jsonl"
OUT2 = L.OUT.parent / "bg2-rows.jsonl"
LAB3 = "v3+F3: fuse F1+F2+F3+sL +hold gate:level+cap"
VARS = (("frozen v3, n = 6 (G 72)", "v3", 72.0), ("v3 + F3, G 72 (h 18)", "v3F3", 72.0), ("v3 + F3, G 96 (h 24)", "v3F3", 96.0))
_M = {}


def module():
    """exec copy of shadow_v2_step3 returning also z(F3) and F3 per tick; tables copied from the frozen setup"""
    if "m" in _M:
        return _M["m"]
    import types
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    import r2
    r2._setup()
    V.setup()
    src = Path(s3.__file__).read_text()
    a = '"rebases": rebases, "s_f": s_f}'
    assert src.count(a) == 1
    src = src.replace(a, '"rebases": rebases, "s_f": s_f, "zc3": zc3_hist, "x3": x["F3"]}')
    m = types.ModuleType("s3_bg")
    m.__file__ = s3.__file__
    exec(compile(src, "s3_bg", "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    m.LOSS[LAB3] = ("fuse", ("sum", ("F1", "F2", "F3")))
    m.GATE[LAB3] = V.GATE
    m.HOLD.add(LAB3)
    _M["m"] = m
    return m


def _two(it):
    import det_eval as d
    import gt3
    import gtl_fix as FX
    import k5_contrib as K
    import r2
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    from runpath import resolve
    import bpass as B
    m = module()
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
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    out = {**it, "duration": run.duration, "flows": {}}
    t_end = run.duration - d.SHUTDOWN_S
    for s, df in fl.items():
        if s == "sub-ctrl" or s not in view:
            continue
        E, _code = view[s]
        eps, _ab = FX.merge([(a, b) for a, b in E])
        t = df.t.to_numpy()
        hours = max(0.0, t_end - d.WARMUP_S) / 3600
        fo = {"hours": hours, "rows": {}}
        for name, lab, G in VARS:
            rr = m.run_cusum(df, V.LABEL if lab == "v3" else LAB3, G, False)
            sp = s5.on_spans(rr, m.THETA_ON)
            on = np.zeros(len(t), bool)
            for a, b, _o in sp:
                on |= (t >= a) & (t <= b)
            starts = [a for a, _b, _o in sp if d.WARMUP_S <= a <= t_end]
            outside = sum(1 for x in starts if not any(ea - 1.0 <= x <= eb_ for ea, eb_ in eps))
            ep = []
            for a, b in eps:
                if a < d.WARMUP_S:
                    continue
                k = (t >= a) & (t <= b)
                z3, x3 = rr["zc3"][k], rr["x3"][k]
                ep.append({"on": bool(on[k].any()), "gmax_h": float(rr["G"][k].max() / (G / 2)) if k.any() else None,
                           "z3_med": float(np.nanmedian(z3)) if np.isfinite(z3).any() else None,
                           "z3_max": float(np.nanmax(z3)) if np.isfinite(z3).any() else None,
                           "x3_med": float(np.nanmedian(x3)) if np.isfinite(x3).any() else None,
                           "x3_max": float(np.nanmax(x3)) if np.isfinite(x3).any() else None})
            fo["rows"][name] = {"episodes": ep, "starts": len(starts), "outside": outside,
                                "spans": [[round(float(a), 3), round(float(b), 3)] for a, b, _o in sp]}
        out["flows"][s] = fo
    return out


def two(it):
    try:
        return _two(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def table2():
    rows = [json.loads(x) for x in open(OUT2) if x.strip()]
    bad = [r["run"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    p = lambda v, q: float(np.percentile([x for x in v if x is not None], q)) if any(x is not None for x in v) else float("nan")  # noqa: E731
    L_ = [f"Runs read {len(rows)} (errors {len(bad)}{': ' + ', '.join(bad) if bad else ''}); video flows only.", "",
          "| cell (runs) | detector | GT-L episodes | alarm on in the episode | highest g / h p50 / p90 | F3 in episode p50 of median / p90 of max | "
          "z(F3) in episode p50 of median / p90 of max | alarm starts / flow-h | of which outside any GT-L episode [a - 1 s, b] / flow-h |",
          "|---|---|---|---|---|---|---|---|---|"]
    for cell in ("s065u050", "s065u070", "s065u085"):
        rs = [r for r in rows if r["cell"] == cell]
        for name, _lab, _G in VARS:
            fs = [f for r in rs for f in r["flows"].values()]
            eps = [e for f in fs for e in f["rows"][name]["episodes"]]
            h = sum(f["hours"] for f in fs)
            st = sum(f["rows"][name]["starts"] for f in fs)
            ou = sum(f["rows"][name]["outside"] for f in fs)
            onr = f"{sum(e['on'] for e in eps) / len(eps):.3f}" if eps else "-"
            L_.append(f"| {cell} ({len(rs)}) | {name} | {len(eps)} | {onr} | {p([e['gmax_h'] for e in eps], 50):.2f} / {p([e['gmax_h'] for e in eps], 90):.2f} | "
                      f"{p([e['x3_med'] for e in eps], 50):.4f} / {p([e['x3_max'] for e in eps], 90):.4f} | "
                      f"{p([e['z3_med'] for e in eps], 50):.2f} / {p([e['z3_max'] for e in eps], 90):.2f} | {st / h:.2f} | {ou / h:.2f} |")
    (HERE / "bg-step2.md").write_text("\n".join(L_) + "\n")
    print("\n".join(L_))


def _one(it):
    import pandas as pd
    import det_eval as d
    import gt3
    import gtl_fix as FX
    import k5_contrib as K
    from runpath import resolve
    import bpass as B
    rd = resolve(it["path"])
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
        view = gt3.view_of(run, eb, lb, need_path=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    pub = rd / "publishers" / run.pub
    out = {**it, "duration": run.duration, "flows": {}}
    t_end = run.duration - d.SHUTDOWN_S
    for s in run.subs:
        if s == "sub-ctrl" or s not in view:
            continue
        cf = pd.read_csv(rd / "clients" / f"{s}-frames.csv")
        pf = pd.read_csv(pub / f"{s}-frames.csv")
        ow = pd.read_csv(pub / f"{s}-owd.csv").dropna(subset=["owd_max_us"])
        cc = pd.read_csv(pub / f"{s}-cc.csv")
        fr = cf.merge(pf[["index", "write_us"]], on="index", how="left")
        fr = fr[fr.recv_us.notna() & (fr.recv_us > 0)].copy()
        fr["t"] = [run.t_unix_us(v) for v in fr.send_us]
        bt = ow.t_us.to_numpy(float)
        arr = bt + ow.owd_max_us.to_numpy(float)
        # last packet of the frame: latest bin whose packets had all arrived by recv_us (+1 ms)
        cm = np.maximum.accumulate(arr)            # arrival is monotone in practice; guard with the running max
        idx = np.searchsorted(cm, fr.recv_us.to_numpy(float) + 1000, side="right") - 1
        net = np.where(idx >= 0, ow.owd_max_us.to_numpy(float)[np.clip(idx, 0, None)], np.nan) / 1000
        f_owd = fr.owd_us.to_numpy(float) / 1000
        f_base, p_base = np.nanmin(f_owd), float(ow.owd_min_us.min()) / 1000
        fr["above"] = f_owd - f_base
        fr["net"] = net - p_base
        fr["snd"] = fr["above"] - fr["net"]
        fr["app"] = (fr.write_us - fr.send_us) / 1000
        E, _code = view[s]
        eps, _ab = FX.merge([(a, b) for a, b in E])
        eps = [(a, b) for a, b in eps if a >= d.WARMUP_S]
        ct = np.array([run.t_unix_us(v) for v in cc.t_us])
        inside_c = np.zeros(len(ct), bool)
        inside_f = np.zeros(len(fr), bool)
        for a, b in eps:
            inside_c |= (ct >= a) & (ct <= b)
            inside_f |= (fr.t.to_numpy() >= a) & (fr.t.to_numpy() <= b)
        valid_c = (ct >= d.WARMUP_S) & (ct <= t_end)
        valid_f = (fr.t.to_numpy() >= d.WARMUP_S) & (fr.t.to_numpy() <= t_end)
        # frames waiting in the app queue at each cc sample
        su, wu = pf.send_us.to_numpy(float), pf.write_us.to_numpy(float)
        q_fr = np.array([int(((su <= u) & (wu > u)).sum()) for u in cc.t_us.to_numpy(float)])

        def part(m):
            g = fr[m]
            return {k: [round(float(v), 3) for v in g[k].to_numpy() if np.isfinite(v)] for k in ("above", "net", "snd", "app")}

        def back(m):
            return {"backlog": cc.backlog_bytes.to_numpy(float)[m].tolist(), "unsent": cc.quic_unsent_bytes.to_numpy(float)[m].tolist(),
                    "queue": cc.queue_bytes.to_numpy(float)[m].tolist(), "q_frames": q_fr[m].tolist()}
        ep_rows = []
        for a, b in eps:
            k = (fr.t.to_numpy() >= a) & (fr.t.to_numpy() <= b)
            kc = (ct >= a) & (ct <= b)
            g = fr[k]
            j = int(np.nanargmax(g.above.to_numpy())) if len(g) and np.isfinite(g.above).any() else None
            ep_rows.append({"a": a, "b": b, "worst": None if j is None else
                            {k2: float(g[k2].iloc[j]) for k2 in ("above", "net", "snd", "app")},
                            "backlog_max": float(cc.backlog_bytes[kc].max()) if kc.any() else None})
        out["flows"][s] = {"in_f": part(inside_f), "out_f": part(valid_f & ~inside_f), "in_c": back(inside_c),
                           "out_c": back(valid_c & ~inside_c), "episodes": ep_rows,
                           "matched_frames": int(np.isfinite(net).sum()), "frames": len(fr)}
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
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
    p = lambda v, q: float(np.percentile(v, q)) if len(v) else float("nan")  # noqa: E731
    L_ = [f"Runs read {len(rows)} (errors {len(bad)}{': ' + ', '.join(bad) if bad else ''}).", "",
          "Per frame (frames generated inside / outside the GT-L episodes, video flows), ms above base, p50 / p90:", "",
          "| cell | where | frames | frame delay above base | network part | sender part | of which app queue | frames matched to a packet bin |",
          "|---|---|---|---|---|---|---|---|"]
    for cell in ("s065u050", "s065u070", "s065u085"):
        rs = [r for r in rows if r["cell"] == cell]
        for w in ("in", "out"):
            v = {k: [x for r in rs for f in r["flows"].values() for x in f[f"{w}_f"][k]] for k in ("above", "net", "snd", "app")}
            mt = sum(f["matched_frames"] for r in rs for f in r["flows"].values())
            tot = sum(f["frames"] for r in rs for f in r["flows"].values())
            L_.append(f"| {cell} | {'inside' if w == 'in' else 'outside'} | {len(v['above'])} | " +
                      " | ".join(f"{p(v[k], 50):.1f} / {p(v[k], 90):.1f}" for k in ("above", "net", "snd", "app")) +
                      (f" | {mt} / {tot} |" if w == "in" else " | |"))
    L_ += ["", "Worst frame of each episode (highest delay above base), ms, p50 / p90 over episodes:", "",
           "| cell | episodes | worst frame delay | its network part | its sender part | its app queue |", "|---|---|---|---|---|---|"]
    for cell in ("s065u050", "s065u070", "s065u085"):
        ws = [e["worst"] for r in rows if r["cell"] == cell for f in r["flows"].values() for e in f["episodes"] if e["worst"]]
        L_.append(f"| {cell} | {len(ws)} | " + " | ".join(
            f"{p([w[k] for w in ws if np.isfinite(w[k])], 50):.1f} / {p([w[k] for w in ws if np.isfinite(w[k])], 90):.1f}"
            for k in ("above", "net", "snd", "app")) + " |")
    L_ += ["", "Sender backlog, cc.csv samples every 50 ms, inside / outside the episodes (after warm-up, before shutdown):", "",
           "| cell | where | samples | backlog bytes p50 / p90 / max | QUIC unsent p90 / max | app queue bytes max | frames in the app queue max | share of samples with backlog > 0 |",
           "|---|---|---|---|---|---|---|---|"]
    for cell in ("s065u050", "s065u070", "s065u085"):
        rs = [r for r in rows if r["cell"] == cell]
        for w in ("in", "out"):
            v = {k: [x for r in rs for f in r["flows"].values() for x in f[f"{w}_c"][k]] for k in ("backlog", "unsent", "queue", "q_frames")}
            n = len(v["backlog"])
            if not n:
                L_.append(f"| {cell} | {'inside' if w == 'in' else 'outside'} | 0 | - | - | - | - | - |")
                continue
            L_.append(f"| {cell} | {'inside' if w == 'in' else 'outside'} | {n} | {p(v['backlog'], 50):.0f} / {p(v['backlog'], 90):.0f} / {max(v['backlog']):.0f} | "
                      f"{p(v['unsent'], 90):.0f} / {max(v['unsent']):.0f} | {max(v['queue']):.0f} | {max(v['q_frames'])} | {np.mean(np.array(v['backlog']) > 0):.3f} |")
    (HERE / "bg-step1.md").write_text("\n".join(L_) + "\n")
    print("\n".join(L_))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "table":
        table()
        sys.exit()
    if a and a[0] == "table2":
        table2()
        sys.exit()
    if a and a[0] == "step2":
        jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
        its = L.items()
        with Pool(jobs) as pl, OUT2.open("w") as fh:
            for r in pl.imap_unordered(two, its):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                print(r["run"], r.get("error", ""), r.get("tb", "")[-600:], flush=True)
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = L.items()
    print(len(its), "runs", flush=True)
    with Pool(jobs) as pl, OUT.open("w") as fh:
        for r in pl.imap_unordered(one, its):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            print(r["run"], r.get("error", ""), r.get("tb", "")[-600:], flush=True)
