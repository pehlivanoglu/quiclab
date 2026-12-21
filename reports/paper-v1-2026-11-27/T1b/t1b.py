#!/usr/bin/env python3
"""T1b (user note 2026-11-28): holes in the ground truths, questions 1-4, 6, 7 (question 5: t1b_q5.py). Read only.

    t1b.py rows [--jobs N]        -> scratchpad/t1b/rows.jsonl (546 step-B runs, 6 detectors, 100 shifts of the v3 spans)
    t1b.py calm [--jobs N]        -> scratchpad/t1b/calm.jsonl (GT-L label time on the emulation calm runs of B2)

Inputs: step-B rows (stepb_report.prep), stored alarm spans (breport.spans_all), and per run, read from the run folder
(lookup quiclab then /mnt/sbddisk, runpath.resolve; folder state checked unchanged before / after):
  GT3 source B rebuilt in memory (gt3.run_truth(source="B"), the same call as stepb_rows.py:95), viewed with
  need_path=False (filter off) next to the stored filtered view; v3-plan.json (the client's path hops); truth/gt1.csv.
Scorers unchanged: stepb_report.flow_score / gtq_score. New counts, defined here (FLAG):
  Q1 flows without a forward GT-Q episode: their raw alarm starts (after warm-up) by GT-L class; GT-Q precision with
     them counted false; GT-L precision with and without these flows.
  Q2 GT-L with the need_path filter off: flow_score on the unfiltered GT3 source B episodes and labels.
  Q3 GT-L label time (5 ms cells, warm-up .. end - 1 s) and alarm starts per label; FA per wall-clock flow-hour =
     flow_score with fa_all (starts not TP and not inside an episode) / all flow time after the warm-up.
  Q4 GT-L delay: unclipped (lat_u) and the clipped one; counts of negatives and of delays in (1.9, 2.0] s.
  Q6 time inside GT-Q collars / gray / GT-L 2 s windows; GT-Q precision when only the GT-Q episodes overlapping a GT-L
     episode keep their collar (others: alarms there false, or ignored); shifted random alarms (stepb_report.shifted,
     100 shifts, rng [20261119, crc32(run)]) scored against GT-Q, GT-L, GT-H 600 and GT1.
  Q7 GT1 precision: merged starts (flow's GT-Q W) inside [start - W, end + d_obs + W] of a GT1 episode on a hop of
     the client's path (d_obs = the flow's median GT-Q d_obs, stepb_report.prep); flows without a forward GT-Q
     episode have no W: their starts are counted apart (inside a GT1 episode or not, no collar).
"""
from __future__ import annotations

import csv
import json
import math
import sys
import zlib
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
Q = HERE.parents[2]
sys.path[:0] = [str(P1 / "B"), str(REP / "paper-v1-2026-11-26" / "B3"), str(REP / "scoring-audit-2026-11-19"),
                str(REP / "k5-contrib-2026-11-19"), str(REP), str(Q / "scripts")]
SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/t1b")
DETS = ("v3-x1", "frozen", "D2-gcc", "D3-10ms-200ms", "D4-rfc8382", "D1-bw")
NSHIFT = 100
_S = None


def union_len(iv, lo, hi):
    iv = sorted((max(lo, a), min(hi, b)) for a, b in iv if b > lo and a < hi)
    tot, cur = 0.0, None
    for a, b in iv:
        if cur is None or a > cur[1]:
            tot += (cur[1] - cur[0]) if cur else 0.0
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    return tot + ((cur[1] - cur[0]) if cur else 0.0)


def merged_starts(sp, W):
    import stepb_report as S
    out = []
    for x in sorted(a for a, b in sp if a >= S.WARM):
        if not out or x - out[-1] > W:
            out.append(x)
    return out


def lclass(f, x):
    import stepb_report as S
    code, inep = f["_code"], f["_inep"]
    k = min(len(code) - 1, int(x / S.GRID))
    if any(a - S.PRE <= x <= min(b, a + S.POST) for a, b in f["gtl"] if a >= S.WARM):
        return "TP"
    if inep[k]:
        return "in-episode"
    return {S.CLEAR: "CLEAR", S.AMB: "AMBIGUOUS", S.NODATA: "NO_DATA"}.get(int(code[k]), "other")


def prec_counts(f, sp, gt1):
    """GT-Q (+ variants), GT-H, GT1 precision counts for one flow with a forward GT-Q episode."""
    fwd = [e for e in f["gtq"] if e["dir"] == "forward"]
    W = f["_W"]
    m = merged_starts(sp, W)
    gl = [(a, b) for a, b in f["gtl"]]
    col = [(e["t0"] - e["W"], e["t1"] + (e["d_obs"] or 0.0) + e["W"], e) for e in fwd]
    keep = [(lo, hi) for lo, hi, e in col if any(a <= e["t1"] and e["t0"] <= b for a, b in gl)]
    harm = [(lo, hi) for lo, hi, e in col if e["harm"]]
    g1 = [(s - W, e + f["_dobs"] + W) for s, e, _q in gt1]
    gray = f["gray"]
    c = Counter()
    for x in m:
        ing = any(a <= x <= b for a, b in gray)
        inq = any(lo <= x <= hi for lo, hi, _ in col)
        ink = any(lo <= x <= hi for lo, hi in keep)
        inh = any(lo <= x <= hi for lo, hi in harm)
        c["n"] += 1
        if inq:
            c["q_tp"] += 1
        elif not ing:
            c["q_fp"] += 1
        # variant: only GT-L-overlapping collars count; other collars false
        if ink:
            c["k_tp"] += 1
        elif not ing or inq:
            c["k_fp"] += 1
        # variant: other collars ignored
        if ink:
            c["i_tp"] += 1
        elif not inq and not ing:
            c["i_fp"] += 1
        if not ing or inq:
            c["h_den"] += 1
            c["h_tp"] += inh
        c["g1_tp"] += any(lo <= x <= hi for lo, hi in g1)
    return c


def _row(line):
    import stepb_report as S
    import det_eval as d
    import gt3
    import k5_contrib as K
    from runpath import resolve
    r = json.loads(line)
    S.prep(r)
    rd = resolve(str(Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    run = d.Run(rd)
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    v0 = gt3.view_of(run, eb, lb, need_path=False)
    plan = json.loads((rd / "v3-plan.json").read_text())
    hops = defaultdict(set)
    for e in plan["egress"].values():
        for c in e["clients"]:
            hops[c].add(e["hop"])
    G1 = defaultdict(list)
    g1f = rd / "truth" / "gt1.csv"
    if g1f.exists():
        for x in csv.DictReader(open(g1f)):
            G1[x["hop"]].append((float(x["start_s"]), float(x["end_s"]), float(x["q_max_ms"] or "nan")))
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    dur = r["duration"]
    lo_t, hi_t = S.WARM, dur - S.SHUT
    aqm = r.get("aqm")
    out = {"run": r["run"], "aqm": aqm, "type": r.get("type"), "topology": r.get("topology"), "cake": aqm == "cake",
           "fb": str(r.get("type", "")).startswith("fb"), "flows": {}, "det": {}, "shift": {},
           "gt1_peaks": [(h, q) for h, v in G1.items() for _a, _b, q in v]}
    F0 = {}
    for s, f in r["flows"].items():
        fwd = [e for e in f["gtq"] if e["dir"] == "forward"]
        gl = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
        code, inep = f["_code"], f["_inep"]
        lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
        cc = code[lo_k:hi_k]
        ie = inep[lo_k:hi_k]
        mine = [e for e in eb if e["flow"] == s and e["t_on"] >= S.WARM]
        drop = [e for e in mine if not e["path_queue_episodes"]]
        gt1 = [x for h in hops.get(s, ()) for x in G1.get(h, [])]
        fi = {"sub_ctrl": s == "sub-ctrl", "noq": not fwd, "t_all": (hi_k - lo_k) * S.GRID,
              "t_clear": float(((cc == S.CLEAR) & ~ie).sum()) * S.GRID, "t_amb": float(((cc == S.AMB) & ~ie).sum()) * S.GRID,
              "t_nodata": float(((cc == S.NODATA) & ~ie).sum()) * S.GRID, "t_ep": float(ie.sum()) * S.GRID,
              "t_collar": union_len([(e["t0"] - e["W"], e["t1"] + (e["d_obs"] or 0.0) + e["W"]) for e in fwd], lo_t, hi_t),
              "t_gray": union_len(f["gray"], lo_t, hi_t),
              "t_gtlwin": union_len([(a - S.PRE, min(b, a + S.POST)) for a, b in gl], lo_t, hi_t),
              "q_n": len(fwd), "q_ovl_gtl": sum(1 for e in fwd if any(a <= e["t1"] and e["t0"] <= b for a, b in f["gtl"])),
              "q_dur": [round(e["t1"] - e["t0"], 4) for e in fwd], "l_dur": [round(b - a, 3) for a, b in gl],
              "g1_n": len(gt1), "g1_dur": [round(b - a, 3) for a, b, _q in gt1],
              "np_drop_n": len(drop), "np_drop_s": sum(e["t_end"] - e["t_on"] for e in drop), "np_all_n": len(mine)}
        out["flows"][s] = fi
        # filter-off copy
        E0, code0 = v0[s]
        g = dict(f)
        g["gtl"] = [(a, b) for a, b in E0]
        g["_code"] = code0
        ie0 = np.zeros(len(code0), bool)
        for a, b in g["gtl"]:
            if a >= S.WARM:
                ie0[int(a / S.GRID):int(b / S.GRID) + 1] = True
        g["_inep"] = ie0
        g["_calm"] = {"clear": float((code0[lo_k:hi_k] == S.CLEAR).sum()) * S.GRID}
        F0[s] = (g, gt1)
    spans = _S.get(r["run"]) or {}
    for det in DETS:
        sp_all = spans.get(det)
        if sp_all is None:
            continue
        acc = Counter()
        T, Qs, T0, TW = [], [], [], []
        lab = Counter()
        lat, latu = [], []
        for s, f in r["flows"].items():
            sp = sp_all.get(s)
            if sp is None:
                continue
            sp = [tuple(v[:2]) for v in sp]
            t = S.flow_score(f, dur, {}, sp)
            T.append(dict(t))
            Qs.append(dict(S.gtq_score(f, {}, sp)))
            TW.append(dict(S.flow_score(f, dur, {"fa_all": True}, sp)))
            g, gt1 = F0[s]
            T0.append(dict(S.flow_score(g, dur, {}, sp)))
            st = sorted(a for a, b in sp if a >= S.WARM)
            for x in st:
                lab[lclass(f, x)] += 1
            fi = out["flows"][s]
            if fi["noq"]:
                acc["noq_flows"] += 1
                acc["noq_starts"] += len(st)
                for x in st:
                    acc[f"noq_{lclass(f, x)}"] += 1
                    acc["noq_in_gt1"] += any(a <= x <= b for a, b, _q in gt1)
                acc[f"noq_starts|{'sub-ctrl' if fi['sub_ctrl'] else 'video'}"] += len(st)
                acc["noq_l_tp"] += t["tp"]
                acc["noq_l_fp"] += t["fp"]
            else:
                acc.update(prec_counts(f, sp, gt1))
            acc["all_t"] += fi["t_all"]
        out["det"][det] = {"T": T, "Q": Qs, "T0": T0, "TW": TW, "acc": dict(acc), "lab": dict(lab)}
    # shifted random alarms of detector v3 (stepb_report.shifted)
    sp_all = spans.get("v3-x1") or {}
    rng = np.random.default_rng([S.SEED, zlib.crc32(r["run"].encode())])
    sh = Counter()
    for s, f in r["flows"].items():
        sp = sp_all.get(s)
        if sp is None:
            continue
        f2 = dict(f)
        f2["spans"] = [tuple(v[:2]) for v in sp]
        gt1 = F0[s][1]
        for _ in range(NSHIFT):
            ss = S.shifted(f2, dur, rng)
            t = S.flow_score(f, dur, {}, ss)
            sh["l_tp"] += t["tp"]
            sh["l_fp"] += t["fp"]
            if not out["flows"][s]["noq"]:
                c = prec_counts(f, ss, gt1)
                sh.update(c)
    out["shift"] = dict(sh)
    for f in r["flows"].values():
        for k in ("_code", "_inep"):
            f.pop(k, None)
    return out


def row_w(line):
    try:
        return _row(line)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line)["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def init():
    global _S
    import breport
    _S = breport.spans_all()


def calm_one(item):
    """GT-L label time on one emulation calm run (B2 list), GT3 source B with need_path as stepb_rows."""
    import det_eval as d
    import gt3
    import k5_contrib as K
    import stepb_report as S
    from runpath import resolve
    run_name, camp = item
    rd = resolve(str(Q / ".runs" / camp / run_name))
    before = K.folder_state(rd)
    run = d.Run(rd)
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    v = gt3.view_of(run, eb, lb, need_path=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    plan = json.loads((rd / "v3-plan.json").read_text())
    lo_t, hi_t = S.WARM, run.duration - S.SHUT
    res = Counter()
    for s, (E, code) in v.items():
        lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
        ie = np.zeros(len(code), bool)
        for a, b in E:
            if a >= S.WARM:
                ie[int(a / S.GRID):int(b / S.GRID) + 1] = True
        cc, ii = code[lo_k:hi_k], ie[lo_k:hi_k]
        res["t_all"] += (hi_k - lo_k) * S.GRID
        res["t_clear"] += float(((cc == S.CLEAR) & ~ii).sum()) * S.GRID
        res["t_amb"] += float(((cc == S.AMB) & ~ii).sum()) * S.GRID
        res["t_nodata"] += float(((cc == S.NODATA) & ~ii).sum()) * S.GRID
        res["t_ep"] += float(ii.sum()) * S.GRID
        res["episodes"] += sum(1 for a, b in E if a >= S.WARM)
    return {"run": run_name, "aqm": plan.get("aqm"), **res}


def calm_w(item):
    try:
        return calm_one(item)
    except Exception as ex:  # noqa: BLE001
        return {"run": item[0], "error": repr(ex)}


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    if a[0] == "rows":
        import b3
        lines = [x for x in open(b3.STEPB) if x.strip() and '"error"' not in x[:300]]
        if "--only" in a:
            lines = lines[:int(a[a.index("--only") + 1])]
        with Pool(jobs, initializer=init, maxtasksperchild=40) as p, (SCR / "rows.jsonl").open("w") as fh:
            for k, r in enumerate(p.imap_unordered(row_w, lines), 1):
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                if "error" in r or k % 25 == 0:
                    print(k, r["run"], r.get("error", ""), flush=True)
    elif a[0] == "calm":
        its = [(r["run"], r["campaign"]) for r in map(json.loads, open(P1 / "B" / "calm.jsonl")) if r["src"] == "emulation"]
        with Pool(jobs) as p, (SCR / "calm.jsonl").open("w") as fh:
            for r in p.imap_unordered(calm_w, its):
                fh.write(json.dumps(r) + "\n")
