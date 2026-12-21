#!/usr/bin/env python3
"""Delay matrix (user 2026-11-22, item 1): per frozen E1-0.5 event, every client's queueing delay against the delay of
the clients that alarmed in it. Sender-side information only (ACK log, own alarms); the plan / GT are used only to
score. The frozen event rule and the frozen readers are unchanged; this is a third matrix next to the alarm matrix
(and the matrix-2 of het2.py).

    dmatrix.py features [--jobs N]   -> dm-feat.jsonl (one line per run, resumable: done runs are skipped)
    dmatrix.py report               -> dm.md (distributions, candidate rules, sensitivity)

Per run (the 263 development runs of npr-step0b rows): per client, per-ACK queueing delay = owd_us - causal running
minimum, in 33 ms ticks of SEND time (qdelay.py client_ticks, Q1 / Q2; no RTT alignment needed, see qdelay.md).
Per event e (t0 = first onset, close = t0 + 0.5 s, ones = alarming clients):
  baseline B = [t0 - 2.5 s, t0 - 0.5 s]  (FLAG: ends 0.5 s before t0 because the delay rises before the alarm; the
               frozen detector's alarm lag is ~0.4 s)
  span S_end, three versions (FLAG, user decides): start t0 - 0.5 s; end
      "w"    = close (the event window),
      "2s"   = t0 + 2 s,
      "alarm"= the latest end of an alarm span (frozen v2-owd spans of step-B) of the event's alarming clients that
               is open at close, capped at t0 + 10 s (no open span: close).
  reference R(tick) = median over the event's alarming clients other than c (leave-one-out), a tick needs at least
               half of them with a value (qdelay G1).
  features of client c: n (ticks with own and R), slope (least squares of own on R over B + S), corr, R_rise =
               max R over S - median R over B, own_rise = p90 own over S - median own over B, carry = own_rise /
               R_rise, minres = min over S ticks with R clearly up (R > median_B + max(3 sd_B, 2 ms)) of own - R.
  An alarming client with no other alarming client has no reference (features None).
Scoring labels (never used to build the matrix): member = c in a truth set the event's 'hot' list names; non-member =
c in no hot set; alarm-matrix value x = 1 / 0 / NA from the frozen event.
"""
import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT / "reports" / "qdelay-2026-11-22"), str(ROOT / "reports"), str(ROOT / "scripts")]
TICK = 0.033
SPANS = ("w", "2s", "alarm")
import os
INPUT = os.environ.get("DM_INPUT", "mean")   # "mean": per-ACK mean by send tick (v2); "f1": the detector's F1 (f1input.py)
OUT = HERE / ("dm-feat3.jsonl" if INPUT == "f1" else "dm-feat2.jsonl")     # v2 (unit-free features, GOP-based baselines); v1 dm-feat.jsonl kept, partial
BASE_GOPS = (1, 2, 4)      # baseline length in GOPs (FLAG; GOP from the publisher, default 1 s)
LAG_GOPS = (0.0, 0.5)      # baseline ends this many GOPs before t0 (FLAG)
SPANS2 = ("w", "alarm")


def stepb_spans():
    idx = {}
    with (ROOT / "reports" / "scoring-audit-2026-11-19" / "stepb" / "rows.jsonl").open() as fh:
        for x in fh:
            n = x[9:x.find('"', 9)]
            idx[n] = x
    return idx


def feats(own, R, b_sl, s_sl):
    """Unit-free features (v2): z = R_rise / sd of R over the baseline (no ms floor); carry = own_rise / R_rise;
    rel_res = min over ticks with R above its baseline by > 3 sd of (own - R) / R_rise; slope; n; R_sd (ms, to
    report how small the calm noise gets)."""
    Rb, Rs, ob, os_ = R[b_sl], R[s_sl], own[b_sl], own[s_sl]
    allR, allo = np.concatenate([Rb, Rs]), np.concatenate([ob, os_])
    both = ~np.isnan(allR) & ~np.isnan(allo)
    n = int(both.sum())
    slope = float(np.polyfit(allR[both], allo[both], 1)[0]) if n >= 10 and np.var(allR[both]) > 0 else None
    rb = Rb[~np.isnan(Rb)]
    obb = ob[~np.isnan(ob)]
    if len(rb) < 5 or not (~np.isnan(Rs)).any():
        return [n, slope, None, None, None, None]
    base, sd = float(np.median(rb)), float(np.std(rb))
    rise = float(np.nanmax(Rs) - base)
    z = rise / sd if sd > 0 else (float("inf") if rise > 0 else 0.0)
    carry = rel = None
    if len(obb) and (~np.isnan(os_)).any() and rise > 0:
        carry = float(np.nanpercentile(os_, 90) - np.median(obb)) / rise
        up = ~np.isnan(Rs) & ~np.isnan(os_) & (Rs > base + 3 * sd)
        rel = float(np.min(os_[up] - Rs[up])) / rise if up.any() else None
    r4 = lambda v: None if v is None else (round(v, 4) if np.isfinite(v) else 1e9)  # noqa: E731
    return [n, r4(slope), r4(z), r4(carry), r4(rel), round(sd, 4)]


def run_one(args):
    line, sbline = args
    import det_eval as d
    import qdelay as Q
    from runpath import run_dir
    r = json.loads(line)
    t_start = time.time()
    rd = run_dir(r["campaign"], r["run"])
    run = d.Run(rd)
    ev = r["cands"]["E1-0.5"]
    clients = list(r["clients"])
    if not ev:
        return {"run": r["run"], "events": []}
    nt = int(math.ceil((max(e["close"] for e in ev) + 12) / TICK)) + 10
    ticks = {}
    for c in clients:
        if INPUT == "f1":
            import f1input
            import shadow_v2_step1 as s1
            q = f1input.send_indexed(run, c, nt, s1.tick_s(run))
            if q is not None:
                ticks[c] = q
        else:
            ct = Q.client_ticks(run, c, nt)
            if ct is not None:
                ticks[c] = ct["send"]
    sb = json.loads(sbline) if sbline else {"flows": {}}
    spans = {c: sb["flows"].get(c, {}).get("spans", []) for c in clients}
    truth = r["truth"]
    import yaml
    try:
        pubs = yaml.safe_load((rd / "topology.yaml").read_text()).get("publishers", {})
        gop = float(next(iter(pubs.values())).get("gop_ms", 1000)) / 1000.0
    except Exception:  # noqa: BLE001
        gop = 1.0
    out = []
    for i, e in enumerate(ev):
        t0, cl = e["t0"], e["close"]
        ones = [c for c in e["ones"] if c in ticks]
        hot = [n for n in e.get("hot", []) if n in truth]
        ends = {"w": cl, "2s": t0 + 2.0}
        open_ends = [b for c in e["ones"] for a, b in spans.get(c, []) if a <= cl <= b]
        ends["alarm"] = min(max(open_ends), t0 + 10.0) if open_ends else cl
        rec = {"i": i, "t0": t0, "n_ones": len(e["ones"]), "ends": ends, "c": {}}
        for c in clients:
            if c not in ticks:
                continue
            others = [o for o in ones if o != c]
            fc = {"member": any(c in truth[n]["members"] for n in hot),
                  "x": 1 if c in e["ones"] else (None if c in e["na"] else 0)}
            if others:
                M = np.vstack([ticks[o] for o in others])
                need = max(1, math.ceil(len(others) / 2))
                with np.errstate(all="ignore"), __import__("warnings").catch_warnings():
                    __import__("warnings").simplefilter("ignore")
                    R = np.nanmedian(M, axis=0)
                R[np.sum(~np.isnan(M), axis=0) < need] = np.nan
                for lag in LAG_GOPS:
                    for bg in BASE_GOPS:
                        b_end = t0 - lag * gop
                        b_sl = slice(max(0, int((b_end - bg * gop) / TICK)), max(0, int(b_end / TICK)))
                        for sname in SPANS2:
                            s_sl = slice(int(b_end / TICK), int(ends[sname] / TICK) + 1)
                            fc[f"{sname}|{bg}|{lag:g}"] = feats(ticks[c], R, b_sl, s_sl)
            rec["c"][c] = fc
        out.append(rec)
    return {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "gop_s": gop,
            "fields": ["n", "slope", "z", "carry", "rel_res", "R_sd_ms"], "input": INPUT, "events": out, "wall_s": time.time() - t_start}


def features(jobs):
    done = set()
    if OUT.exists():
        for x in OUT.read_text().splitlines():
            if x.strip():
                try:
                    done.add(json.loads(x)["run"])
                except Exception:  # noqa: BLE001  (a line cut by a kill: the run is redone)
                    pass
    sb = stepb_spans()
    todo = []
    for x in (ROOT / "reports" / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        if "error" in r or not r["truth"] or r["run"] in done:
            continue
        todo.append((x, sb.get(r["run"])))
    print(f"{len(done)} runs done, {len(todo)} to do", flush=True)
    with Pool(jobs, maxtasksperchild=4) as p, OUT.open("a") as fh:
        for res in p.imap_unordered(run_one, todo):
            fh.write(json.dumps(res) + "\n")
            fh.flush()
            print(res["run"], len(res["events"]), f"{res.get('wall_s', 0):.1f}s", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["features"]:
        features(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 2)
    else:
        print(__doc__)
