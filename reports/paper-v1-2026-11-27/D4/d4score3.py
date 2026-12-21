#!/usr/bin/env python3
"""D4 version 3 scoring (Parts 1-4): detector v3 at n = 5 / reference / n = 6 and the baselines, against the
corrected GT-L (gtl_fix.py), GT1 with its own window rule, GT-H 600 on GT-L episodes. Read only on run folders.

    d4score3.py rows [--jobs N] [--only K]   -> scratchpad/d4/rows3.jsonl
    d4score3.py tick [--jobs N]              -> scratchpad/d4/rows3-tick.jsonl (30 frame-rate runs, fixed-tick spans)

Runs and spans as d4score.py (546 step-B rows, 66 K6 rows, 9 random-loss B4 rows; spans of B, D4/rows*.jsonl, the
detector pass). Per run from the run folder (lookup rule, folder state checked): GT3 source B (filter-off view),
v3-plan.json, truth/gt1.csv, the scenario's link delays (gt1.base_rtts), the frame logs (gtq.frame_table).
Definitions (D4 v3 Part 2; FLAG, defined here):
  truth      'new' = corrected GT-L (chains with one onset merged), 'old' = the stored list. Labels unchanged.
  starts     alarm starts >= warm-up. in = start in the window [a - 1 s, min(b, a + 2 s)] of an episode, or inside an
             episode [a, b]. Rule C false = flow_score's CLEAR false starts; rule O false = fa_all false starts (not
             in a window of a detected episode, not inside an episode), rate over the flow time outside episodes.
  P1 (one unit) = in / (in + false), for rule C and rule O.
  GT-H-L     an episode (a >= warm-up) is harmful when a frame generated in [a, b] misses 600 ms (gtq.deadline_misses:
             not complete by t_gen + 0.6 s; head-dropped frames miss at t_gen + 0.6 s; horizon end of the client log);
             t_harm = the earliest such deadline. On at harm = a span covers t_harm. Lead >= x = the first start in
             [a - 1 s, b] lies >= x before t_harm.
  GT1 rule   a start is true when it lies in [s - T_f, e + R_h + T_f] of a GT1 episode (s, e) on a hop h of the
             client's path; T_f = the frame interval, R_h = the largest base RTT (two-way propagation, gt1.base_rtts)
             of the clients whose path crosses h (plan egress). All flows (no GT-Q W / d_obs).
  GT1 delay  as d4score.py (first start in [s - 1 s, min(e, s + 2 s)] of a GT1 episode on the path).
"""
from __future__ import annotations

import csv
import json
import sys
import zlib
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import d4score as D  # noqa: E402  (paths, spans())

SCR = D.SCR
LEVELS, BASES, TICKDETS, NSHIFT = D.LEVELS, D.BASES, D.TICKDETS, D.NSHIFT
LEAD_X = (0.0, 0.25, 0.5, 1.0)
_S = None
TICK = False


def in_union(xs, iv):
    """number of xs inside the union of closed intervals iv"""
    if not len(xs) or not iv:
        return 0
    iv = sorted(iv)
    lo, hi = [iv[0][0]], [iv[0][1]]
    for a, b in iv[1:]:
        if a <= hi[-1]:
            hi[-1] = max(hi[-1], b)
        else:
            lo.append(a)
            hi.append(b)
    x = np.asarray(xs, float)
    k = np.searchsorted(np.asarray(lo), x, side="right") - 1
    ok = k >= 0
    return int((ok & (x <= np.asarray(hi)[np.clip(k, 0, None)])).sum())


def starts_in(st, eps, S):
    """window [a - PRE, min(b, a + POST)] or inside [a, b]: the union is [a - PRE, b] (a + POST is cut at b)"""
    return in_union(st, [(a - S.PRE, b) for a, b in eps if a >= S.WARM])


def harm_eps(eps, frames, horizon, S, gtq):
    """[(t_harm, a, b)] for the harmful episodes (a >= warm-up)."""
    out = []
    if frames is None or not len(frames):
        return out
    tg = frames["t_gen"].to_numpy(dtype=float)
    for a, b in eps:
        if a < S.WARM:
            continue
        due = gtq.deadline_misses(frames[(tg >= a) & (tg <= b)], 0.6, horizon)
        if len(due):
            out.append((float(due[0]), a, b))
    return out


def harm_score(sp, hl, S):
    st = sorted(a for a, b in sp if a >= S.WARM)
    hon, lead = 0, [0] * len(LEAD_X)
    for th, a, b in hl:
        hon += any(x <= th <= y for x, y in sp)
        first = next((x for x in st if a - S.PRE <= x <= b), None)
        for i, v in enumerate(LEAD_X):
            lead[i] += first is not None and th - first >= v
    return {"hn": len(hl), "hon": hon, "lead": lead}


def g1_rule(st, g1w):
    return in_union(st, g1w)


def one_unit(f, dur, sp, S):
    st = sorted(a for a, b in sp if a >= S.WARM)
    t = S.flow_score(f, dur, {}, sp)
    tw = S.flow_score(f, dur, {"fa_all": True}, sp)
    return st, t, tw, starts_in(st, f["gtl"], S)


def flow_det(f, fo_old, g, gt1, g1w, hl_new, hl_old, sp, dur, S, T1B):
    st, t, tw, s_in = one_unit(f, dur, sp, S)
    t0 = S.flow_score(g, dur, {}, sp)
    q = S.gtq_score(f, {}, sp)
    g1n, g1lat = D.gt1_delay(sp, gt1, S)
    hn = harm_score(sp, hl_new, S)
    ho = harm_score(sp, hl_old, S)
    _sto, _to, two, s_in_o = one_unit(fo_old, dur, sp, S)
    return {"n": len(st), "in": s_in, "tp": t["tp"], "fp": t["fp"], "det": t["det"], "ep": t["ep"], "aon": t["aon"],
            "lat": [round(x, 4) for x in t["lat"]], "clear_s": t["calm_s"], "fp_all": tw["fp"], "out_s": tw["calm_s"],
            "det0": t0["det"], "ep0": t0["ep"], "aon0": t0["aon"],
            "in_o": s_in_o, "fp_o": _to["fp"], "fp_all_o": two["fp"], "out_s_o": two["calm_s"],
            "hl": hn, "hl_o": ho, "hq": {"hn": q["hn"], "hon": q["hon"], "lead": list(q["lead_hits"])},
            "g1r": g1_rule(st, g1w), "g1_ep": g1n, "g1_lat": g1lat,
            "n_al": len(st), "dur_al": [round(min(b, dur) - a, 3) for a, b in sp if a >= S.WARM]}


def _row(line):
    import stepb_report as S
    import t1b as T1B
    import det_eval as d
    import gt1 as GT1
    import gt3
    import gtq
    import gtl_fix as FX
    import k5_contrib as K
    from runpath import resolve
    r = json.loads(line)
    S.prep(r)
    rd = resolve(str(D.Q / ".runs" / r["campaign"] / r["run"]))
    before = K.folder_state(rd)
    run = d.Run(rd)
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    v0 = gt3.view_of(run, eb, lb, need_path=False)
    plan = json.loads((rd / "v3-plan.json").read_text())
    hops = defaultdict(set)
    rtt = GT1.base_rtts(run)
    R_h = {}
    for e in plan["egress"].values():
        R_h[e["hop"]] = max((rtt.get(c, 0.0) for c in e["clients"]), default=0.0)
        for c in e["clients"]:
            hops[c].add(e["hop"])
    G1 = defaultdict(list)
    g1f = rd / "truth" / "gt1.csv"
    if g1f.exists():
        for x in csv.DictReader(open(g1f)):
            G1[x["hop"]].append((float(x["start_s"]), float(x["end_s"]), float(x["q_max_ms"] or "nan")))
    frames, horizon = {}, {}
    for s in r["flows"]:
        try:
            fr = gtq.frame_table(run, s)
        except (OSError, KeyError):
            fr = None
        frames[s] = fr
        rv = fr["t_recv"].dropna() if fr is not None and len(fr) else []
        horizon[s] = min(run.duration - d.SHUTDOWN_S, float(rv.max())) if len(rv) else run.duration - d.SHUTDOWN_S
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    dur = r["duration"]
    lo_t, hi_t = S.WARM, dur - S.SHUT
    Tf = 1.0 / run.topology["publishers"][run.pub].get("fps", 30)
    out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "type": r.get("type"), "topology": r.get("topology"),
           "fps": run.topology["publishers"][run.pub].get("fps", 30), "Tf": Tf, "flows": {}}
    sp_all = _S.get(r["run"]) or {}
    for s, f in r["flows"].items():
        fold = dict(f)
        absorbed = FX.fix_flow(f, S)
        fold["gtl"] = f["gtl_old"]
        lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
        E0, code0 = v0[s]
        g = dict(f)
        g["gtl"], ab0 = FX.merge([(a, b) for a, b in E0])
        g["_code"] = code0
        ie0 = np.zeros(len(code0), bool)
        for a, b in g["gtl"]:
            if a >= S.WARM:
                ie0[int(a / S.GRID):int(b / S.GRID) + 1] = True
        g["_inep"] = ie0
        g["_calm"] = {"clear": float((code0[lo_k:hi_k] == S.CLEAR).sum()) * S.GRID}
        gt1 = [x for h in hops.get(s, ()) for x in G1.get(h, [])]
        g1w = [(a - Tf, b + R_h.get(h, 0.0) + Tf) for h in hops.get(s, ()) for a, b, _q in G1.get(h, [])]
        hl_new = harm_eps(f["gtl"], frames[s], horizon[s], S, gtq)
        hl_old = harm_eps(fold["gtl"], frames[s], horizon[s], S, gtq)
        eps_new = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
        eps_old = [(a, b) for a, b in fold["gtl"] if a >= S.WARM]
        fo = {"sub_ctrl": s == "sub-ctrl", "noq": not [e for e in f["gtq"] if e["dir"] == "forward"], "t_all": (hi_k - lo_k) * S.GRID,
              "ep_old": len(eps_old), "ep_new": len(eps_new), "absorbed": absorbed, "absorbed0": ab0,
              "dur_new": [round(b - a, 3) for a, b in eps_new], "hl_n": len(hl_new), "hl_n_old": len(hl_old),
              "det": {}, "shift": {}}
        dets = (*LEVELS, *(TICKDETS if TICK else BASES))
        for det in dets:
            sp = (sp_all.get(det) or {}).get(s)
            if sp is None:
                continue
            sp = [tuple(v[:2]) for v in sp]
            fo["det"][det] = flow_det(f, fold, g, gt1, g1w, hl_new, hl_old, sp, dur, S, T1B)
        for li, det in enumerate(() if TICK else LEVELS):
            sp = (sp_all.get(det) or {}).get(s)
            if sp is None:
                continue
            rng = np.random.default_rng([S.SEED, zlib.crc32((r["run"] + "|" + s).encode()), li])
            f2 = dict(f)
            f2["spans"] = [tuple(v[:2]) for v in sp]
            sh = Counter()
            for _ in range(NSHIFT):
                ss = S.shifted(f2, dur, rng)
                st, t, tw, s_in = one_unit(f, dur, ss, S)
                sh["n"] += len(st)
                sh["in"] += s_in
                sh["fp"] += t["fp"]
                sh["fp_all"] += tw["fp"]
                sh["g1r"] += g1_rule(st, g1w)
            fo["shift"][det] = dict(sh)
        out["flows"][s] = fo
    return out


def row_w(line):
    try:
        return _row(line)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line)["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def init(tick=False):
    global _S, TICK
    TICK = tick
    D.TICK = tick
    _S = D.spans()


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    import b3
    lines = [x for f in (b3.STEPB, D.P1 / "B" / "k6-stepb.jsonl") for x in open(f) if x.strip() and '"error"' not in x[:300]]
    lines += [x for x in open(D.REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl")
              if x.strip() and '"error"' not in x[:300] and ("-nloss-" in x[:120] or "-neglossh-" in x[:120])]
    out = SCR / "rows3.jsonl"
    tick = a[0] == "tick"
    if tick:
        keep = {json.loads(x)["run"] for x in open(HERE / "tick-rows.jsonl") if x.strip() and '"error"' not in x[:300]}
        lines = [x for x in lines if x[9:x.index('"', 9)] in keep]
        out = SCR / "rows3-tick.jsonl"
    if "--only" in a:
        lines = lines[:int(a[a.index("--only") + 1])]
        out = SCR / "rows3-test.jsonl"
    with Pool(jobs, initializer=init, initargs=(tick,), maxtasksperchild=40) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, lines), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)
