#!/usr/bin/env python3
"""D5 Part 1: why the control client (sub-ctrl) raises false alarms. Read only on run folders (folder state checked).

    d5ctrl.py rows [--jobs N] [--only K]   -> scratchpad d5/ctrl-rows.jsonl
    d5ctrl.py example RUN FLOW T0           -> D5/example-<run>-<flow>.csv (5 s around T0, every tick)

Runs: the 546 step-B rows without CAKE and the S2/A1 removed runs (539). Detector v3 at the reference level
(G 67.7), replayed per flow by an in-memory copy of scripts/shadow_v2_step3.py that also records the running mean
and variance of F1 / F2 per tick (history only; the spans are checked equal to B's v3-x1 per flow, 'spans_equal').
Per flow (FLAG, defined here; ticks after the 5 s warm-up):
  ticks, empty (no ACK), carried (no ACK but has data: value held from a previous tick, step1 H_HOLD), no_data,
  ACKs and sent packets per tick (mean), sigma at floor share (armed, unmasked ticks with sigma = the floor, F1 / F2),
  x1 mean inside / outside the GT1 episodes of hops NOT on the flow's path.
Per alarm start (>= warm-up): x1 ms, mean / sigma F1 and F2 (the values used at that tick), z1, z2 (clipped, from
  s_f), loss term (step - fused), g; floor flags; GT-L class for video flows (TP = in [a - 1 s, b] of a corrected
  GT-L episode; FA_C = else in a CLEAR cell; other); inside a GT1 episode on a hop of the path; inside a stimulus
  window (v3-stimuli.csv) of a hop of the path; within 1 s of a video client's alarm start (sub-ctrl only; chance:
  the same with 100 shifted copies of the flow's spans, stepb_report.shifted); queueing delay on the flow's own last
  egress at the start (router metrics backlog x 8 / capacity, nearest 25 ms sample); time since the last keyframe sent.
"""
from __future__ import annotations

import csv
import json
import math
import shutil
import sys
import tempfile
import types
import zlib
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
Q = HERE.parents[2]
sys.path[:0] = [str(P1 / "D4"), str(P1 / "B"), str(REP / "paper-v1-2026-11-26" / "B3"), str(REP / "scoring-audit-2026-11-19"),
                str(REP / "k5-contrib-2026-11-19"), str(REP), str(Q / "scripts")]
SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/17702663-b377-4c54-8472-38043146a953/scratchpad/d5")
SRC = Q / "scripts" / "shadow_v2_step3.py"
NSHIFT = 100
_M = {}
_REF = None


def module():
    """in-memory copy of step3 with per-tick history of mu / var (F1, F2); frozen file unchanged"""
    if "m" in _M:
        return _M["m"]
    import shadow_v2_step3 as s3
    import shadow_v3 as V
    import r2
    r2._setup()
    V.setup()
    src = SRC.read_text()
    a1, b1 = "    G = np.zeros(n)\n", "    G = np.zeros(n)\n    HM1, HV1, HM2, HV2 = (np.full(n, np.nan) for _ in range(4))\n"
    a2 = "        G[k], S[k] = g, s_k\n"
    b2 = a2 + '        HM1[k], HV1[k], HM2[k], HV2[k] = mu["F1"], var["F1"], mu["F2"], var["F2"]\n'
    a3 = '"rebases": rebases, "s_f": s_f}'
    b3 = '"rebases": rebases, "s_f": s_f, "S": S, "hist": (HM1, HV1, HM2, HV2)}'
    for a in (a1, a2, a3):
        assert src.count(a) == 1, a
    src = src.replace(a1, b1).replace(a2, b2).replace(a3, b3)
    m = types.ModuleType("s3_d5")
    m.__file__ = str(SRC)
    exec(compile(src, "s3_d5", "exec"), m.__dict__)
    for name in ("FLOORS", "FIXED_STATS", "LOSS", "GATE"):
        getattr(m, name).clear()
        getattr(m, name).update(getattr(s3, name))
    m.HOLD.clear()
    m.HOLD.update(s3.HOLD)
    _M["m"] = m
    return m


def removed():
    return {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}


def ref_spans():
    out = {}
    for x in open(P1 / "B" / "rows.jsonl"):
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            out[r["run"]] = r["spans"].get("v3-x1", {})
    return out


def kf_times(run, s):
    import pandas as pd
    f = run.sender_file(s, "frames")
    if not f.exists():
        return np.array([])
    kf = pd.read_csv(f)
    return np.sort(np.array([run.t_unix_us(v) for v in kf[kf.keyframe == 1]["send_us"]]))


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
    m = module()
    r = json.loads(line)
    S.prep(r)
    rd = resolve(str(Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        fl = r2.flows(run)
        G1 = defaultdict(list)
        g1f = rd / "truth" / "gt1.csv"
        if g1f.exists():
            for x in csv.DictReader(open(g1f)):
                G1[x["hop"]].append((float(x["start_s"]), float(x["end_s"])))
        stim = defaultdict(list)
        sf = rd / "v3-stimuli.csv"
        if sf.exists():
            for x in csv.DictReader(open(sf)):
                stim[x["hop"]].append((float(x["start"]), float(x["end"])))
        caps = d.capacity_series(run)
        egress = {}
        for hop, path in GT1.router_egresses(run):
            t, backlog, _tx, _dr = GT1.load_samples(run, path)
            egress[hop] = (t, backlog)
        paths = {s: d.path_hops(run, run.pub, s) for s in run.subs}
        kfs = {s: kf_times(run, s) for s in run.subs}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    dur = r["duration"]
    ref = (_REF or {}).get(r["run"], {})
    out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "type": r.get("type"), "topology": r.get("topology"),
           "block": r.get("block"), "flows": {}}
    starts_all = {}
    res = {}
    for s, df in fl.items():
        rr = m.run_cusum(df, V.LABEL, V.G_REF, False)
        sp = [(round(float(dur if a == float("inf") else a), 4), round(float(dur if b == float("inf") else b), 4), round(float(dur if o == float("inf") else o), 4))
              for a, b, o in s5.on_spans(rr, m.THETA_ON)]
        res[s] = (rr, sp)
        starts_all[s] = [a for a, b, o in sp if a >= S.WARM]
    for s, df in fl.items():
        rr, sp = res[s]
        t = df.t.to_numpy()
        k_lo = t >= S.WARM
        acks = df.acks.to_numpy()
        nod = df.no_data.to_numpy().astype(bool)
        masked = df.masked.to_numpy().astype(bool)
        HM1, HV1, HM2, HV2 = rr["hist"]
        fl1, fl2 = m.FLOORS["F1"], m.FLOORS["F2"]
        sd1 = np.maximum(np.sqrt(np.maximum(HV1, 0)), fl1)
        sd2 = np.maximum(np.sqrt(np.maximum(HV2, 0)), fl2)
        live = k_lo & np.isfinite(HM1) & ~masked & ~nod
        F1, F2 = df.F1.to_numpy(), df.F2.to_numpy()
        z1, z2 = rr["s_f"]["F1"] / 2 + 1, rr["s_f"]["F2"] / 2 + 1
        Garr = rr["G"]
        fused = np.nan_to_num(rr["s_f"]["F1"]) + np.nan_to_num(rr["s_f"]["F2"])
        step = np.diff(Garr, prepend=0.0)
        other = [h for hp in paths.values() for h in hp if h not in paths[s]]
        oth_iv = [iv for h in set(other) for iv in G1.get(f"{h[0]}->{h[1]}", [])]
        inside = np.zeros(len(t), bool)
        for a, b in oth_iv:
            inside |= (t >= a) & (t <= b)
        f = r["flows"].get(s)
        eps, code = [], None
        if f is not None:
            eps, _ = FX.merge(f["gtl"])
            code = f["_code"]
        own_hop = paths[s][-1] if paths[s] else None
        eg = egress.get(own_hop)
        cap = caps.get(own_hop) if own_hop else None
        recs = []
        for a in starts_all[s]:
            k = int(np.searchsorted(t, a))
            k = min(k, len(t) - 1)
            rec = {"t": a, "x1": float(F1[k]) if np.isfinite(F1[k]) else None, "x2": float(F2[k]) if np.isfinite(F2[k]) else None,
                   "mu1": float(HM1[k]), "sd1": float(sd1[k]), "mu2": float(HM2[k]), "sd2": float(sd2[k]),
                   "z1": float(z1[k]), "z2": float(z2[k]), "loss": float(step[k] - fused[k]), "g": float(Garr[k]),
                   "fl1": bool(sd1[k] <= fl1 + 1e-12), "fl2": bool(sd2[k] <= fl2 + 1e-12)}
            if eps or code is not None:
                if any(e0 - S.PRE <= a <= e1 for e0, e1 in eps if e0 >= S.WARM):
                    rec["cls"] = "TP"
                elif code is not None and code[min(len(code) - 1, int(a / S.GRID))] == S.CLEAR:
                    rec["cls"] = "FA_C"
                else:
                    rec["cls"] = "other"
            rec["gt1"] = any(lo <= a <= hi for h in paths[s] for lo, hi in G1.get(f"{h[0]}->{h[1]}", []))
            rec["stim"] = any(lo <= a <= hi for h in paths[s] for lo, hi in stim.get(f"{h[0]}->{h[1]}", []))
            if eg is not None and len(eg[0]):
                j = int(np.argmin(np.abs(eg[0] - a)))
                c = [bw for t0_, bw in (cap or [(0.0, math.inf)]) if t0_ <= a][-1]
                rec["q_bytes"] = float(eg[1][j])
                rec["q_ms"] = float(eg[1][j] * 8 / (float(c) * 1e6) * 1000) if math.isfinite(c) else None
            kk = kfs[s]
            if len(kk):
                i = int(np.searchsorted(kk, a)) - 1
                rec["since_kf"] = float(a - kk[i]) if i >= 0 else None
            if s == "sub-ctrl":
                vids = [x for o, st in starts_all.items() if o != "sub-ctrl" for x in st]
                rec["near_video"] = any(abs(x - a) <= 1.0 for x in vids)
            recs.append(rec)
        fo = {"ticks": int(k_lo.sum()), "empty": int(((acks == 0) & k_lo).sum()), "carried": int(((acks == 0) & ~nod & k_lo).sum()),
              "no_data": int((nod & k_lo).sum()), "acks_per_tick": float(acks[k_lo].mean()), "sent_per_tick": float(df.n.to_numpy()[k_lo].mean()),
              "live": int(live.sum()), "floor1": int((live & (sd1 <= fl1 + 1e-12)).sum()), "floor2": int((live & (sd2 <= fl2 + 1e-12)).sum()),
              "sd1_p50": float(np.nanmedian(sd1[live])) if live.any() else None, "sd2_p50": float(np.nanmedian(sd2[live])) if live.any() else None,
              "x1_p50": float(np.nanmedian(F1[live])) if live.any() else None,
              "x1_in_other_gt1": float(np.nanmean(F1[live & inside])) if (live & inside).any() else None,
              "x1_out_other_gt1": float(np.nanmean(F1[live & ~inside])) if (live & ~inside).any() else None,
              "t_in_other_gt1": float((live & inside).sum()), "flow_h": float(k_lo.sum()) * float(np.median(np.diff(t))) / 3600,
              "n_starts": len(starts_all[s]), "dur": [round(b - a, 3) for a, b, o in sp if a >= S.WARM],
              "spans_equal": [list(x) for x in sp] == ref.get(s), "starts": recs}
        if f is not None:
            fo["clear_s"] = f["_calm"]["clear"]
        if s == "sub-ctrl" and starts_all[s]:
            vids = [x for o, st in starts_all.items() if o != "sub-ctrl" for x in st]
            rng = np.random.default_rng([20261128, zlib.crc32(r["run"].encode())])
            f2 = {"spans": [(a, b) for a, b, o in sp]}
            hit = tot = 0
            for _ in range(NSHIFT):
                ss = S.shifted(f2, dur, rng)
                st = [a for a, b in ss if a >= S.WARM]
                tot += len(st)
                hit += sum(any(abs(x - a) <= 1.0 for x in vids) for a in st)
            fo["near_video_chance"] = [hit, tot]
        out["flows"][s] = fo
    return out


def row_w(line):
    try:
        return _row(line)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line)["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def init():
    global _REF
    _REF = ref_spans()


def lines():
    import b3
    rm = removed()
    out = []
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            name = x[9:x.index('"', 9)]
            if name not in rm and '"aqm": "cake"' not in x[:400]:
                out.append(x)
    return out


def example(run_name, flow, t0):
    import det_eval as d
    import k5_contrib as K
    import r2
    import shadow_v3 as V
    from runpath import resolve
    import bpass as B
    m = module()
    line = next(x for x in lines() if x[9:x.index('"', 9)] == run_name)
    r = json.loads(line)
    rd = resolve(str(Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    tmp = Path(tempfile.mkdtemp(dir=B.b3.TMP_ROOT))
    try:
        B.b3.patch_ticks(tmp)
        run = d.Run(rd)
        fl = r2.flows(run)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    assert K.folder_state(rd) == before
    rows = []
    for s, df in fl.items():
        rr = m.run_cusum(df, V.LABEL, V.G_REF, False)
        HM1, HV1, HM2, HV2 = rr["hist"]
        t = df.t.to_numpy()
        sel = (t >= t0 - 2.5) & (t <= t0 + 2.5)
        for k in np.flatnonzero(sel):
            rows.append({"flow": s, "t": round(float(t[k]), 3), "acks": int(df.acks.iloc[k]), "no_data": bool(df.no_data.iloc[k]),
                         "x1_ms": df.F1.iloc[k], "x2_ms": df.F2.iloc[k], "mu1": HM1[k], "sd1": max(math.sqrt(max(HV1[k], 0)), m.FLOORS["F1"]) if np.isfinite(HV1[k]) else None,
                         "mu2": HM2[k], "sd2": max(math.sqrt(max(HV2[k], 0)), m.FLOORS["F2"]) if np.isfinite(HV2[k]) else None,
                         "z1": rr["s_f"]["F1"][k] / 2 + 1, "z2": rr["s_f"]["F2"][k] / 2 + 1, "step": rr["S"][k], "g": rr["G"][k], "score": rr["score"][k],
                         "lost": df.l.iloc[k], "sent": df.n.iloc[k]})
    out = HERE / f"example-{run_name}-{flow}.csv"
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "example":
        example(a[1], a[2], float(a[3]))
        sys.exit()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    ls = lines()
    out = SCR / "ctrl-rows.jsonl"
    if "--only" in a:
        ls = ls[:int(a[a.index("--only") + 1])]
        out = SCR / "ctrl-test.jsonl"
    with Pool(jobs, initializer=init, maxtasksperchild=20) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)
