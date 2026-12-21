#!/usr/bin/env python3
"""D4 Part 2-3 scoring: detector v3 at n = 5, n = 6 and the reference level, and the baselines once, against GT-L,
GT1 and GT-H 600, per flow (the report splits by sub-ctrl, queue type, CC, cell). Read only.

    d4score.py rows [--jobs N] [--only K]   -> scratchpad/d4/rows.jsonl
    d4score.py tick [--jobs N]              -> scratchpad/d4/rows-tick.jsonl (Part 6: the 30 frame-rate runs, spans of
                                               D4/tick-rows.jsonl t25 / t50 x n5 / n6 next to v3-n5 / v3-x1 / v3-n6;
                                               no baselines, no shifts)

Runs: the 546 step-B rows (scoring-audit stepb/rows.jsonl), the 66 K6 non-gate step-B rows (B/k6-stepb.jsonl) and
the 9 random-loss step-B rows of the B4 microbenchmark list (spans D4/rows-rl.jsonl, B's v3-x1 for the reference);
CAKE runs are scored and flagged ('cake'), the report drops them. Spans: B rows (v3-x1 = reference, G = 67.7),
D4/rows.jsonl (v3-n5 G = 60, v3-n6 G = 72), the detector pass (baselines, frozen) via breport.spans_all.
Per run, read from the run folder (lookup quiclab then /mnt/sbddisk, runpath.resolve; folder state checked unchanged):
GT3 source B rebuilt in memory (filter-off view, as T1b Q2), v3-plan.json (the client's path hops), truth/gt1.csv.
Scorers unchanged: stepb_report.flow_score (GT-L, CLEAR rule; fa_all for the wall-clock rate), gtq_score (GT-H 600:
on at harm, lead). GT1 precision: T1b Q7 rule (t1b.prec_counts, g1_tp / n; flows without a forward GT-Q episode
counted apart: start inside a GT1 episode on the path, no collar). New here (FLAG, defined here):
  GT1 delay: per GT1 episode on a hop of the client's path with start s >= warm-up, the first alarm start in the
    GT-L window [s - PRE, min(e, s + POST)] (PRE 1 s, POST 2 s, the same window as flow_score); delay max(0, x - s).
  alarms: starts >= warm-up; duration end - start of those spans (end of run for a span still on).
  shifted random alarms: stepb_report.shifted, 100 shifts per level, rng [SEED, crc32(run), level index].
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
P1 = HERE.parent
REP = HERE.parents[1]
Q = HERE.parents[2]
sys.path[:0] = [str(P1 / "T1b"), str(P1 / "B"), str(REP / "paper-v1-2026-11-26" / "B3"), str(REP / "scoring-audit-2026-11-19"),
                str(REP / "k5-contrib-2026-11-19"), str(REP), str(Q / "scripts")]
SCR = Path("/tmp/claude-1001/-home-ubuntu-Research-Repos-multirelay/17702663-b377-4c54-8472-38043146a953/scratchpad/d4")
LEVELS = ("v3-n5", "v3-x1", "v3-n6")
BASES = ("D1-bw", "D2-gcc", "D3-10ms-200ms", "D4-rfc8382", "frozen")
TICKDETS = ("t25-n5", "t25-n6", "t50-n5", "t50-n6")
NSHIFT = 100
_S = None
TICK = False


def spans():
    import breport
    S = breport.spans_all()
    for x in [*open(HERE / "rows.jsonl"), *open(HERE / "rows-rl.jsonl")]:
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            S.setdefault(r["run"], {}).update(r["spans"])
    if TICK:
        for x in open(HERE / "tick-rows.jsonl"):
            if x.strip() and '"error"' not in x[:300]:
                r = json.loads(x)
                S.setdefault(r["run"], {}).update({k: v for k, v in r["spans"].items() if k in TICKDETS})
    return S


def gt1_delay(sp, gt1, S):
    st = sorted(a for a, b in sp if a >= S.WARM)
    out, n = [], 0
    for s, e, _q in gt1:
        if s < S.WARM:
            continue
        n += 1
        hit = next((x for x in st if s - S.PRE <= x <= min(e, s + S.POST)), None)
        if hit is not None:
            out.append(round(max(0.0, hit - s), 4))
    return n, out


def flow_det(f, g, gt1, sp, dur, noq, S, T1B):
    t = S.flow_score(f, dur, {}, sp)
    t0 = S.flow_score(g, dur, {}, sp)
    tw = S.flow_score(f, dur, {"fa_all": True}, sp)
    q = S.gtq_score(f, {}, sp)
    st = [(a, b) for a, b in sp if a >= S.WARM]
    g1n, g1lat = gt1_delay(sp, gt1, S)
    o = {"tp": t["tp"], "fp": t["fp"], "det": t["det"], "ep": t["ep"], "aon": t["aon"], "lat": [round(x, 4) for x in t["lat"]],
         "clear_s": t["calm_s"], "det0": t0["det"], "ep0": t0["ep"], "aon0": t0["aon"], "fp_all": tw["fp"],
         "hn": q["hn"], "hon": q["hon"], "lead": list(q["lead_hits"]), "g1_ep": g1n, "g1_lat": g1lat,
         "n_al": len(st), "dur_al": [round(min(b, dur) - a, 3) for a, b in st]}
    if noq:
        o["g1_n"] = len(st)
        o["g1_tp"] = sum(any(a <= x <= b for a, b, _q in gt1) for x, _ in st)
    else:
        c = T1B.prec_counts(f, sp, gt1)
        o["g1_n"], o["g1_tp"] = c["n"], c["g1_tp"]
    return o


def _row(line):
    import stepb_report as S
    import t1b as T1B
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
    out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "type": r.get("type"), "topology": r.get("topology"),
           "fps": run.topology["publishers"][run.pub].get("fps", 30), "gt1_file": g1f.exists(), "flows": {}}
    sp_all = _S.get(r["run"]) or {}
    for s, f in r["flows"].items():
        fwd = [e for e in f["gtq"] if e["dir"] == "forward"]
        lo_k, hi_k = int(lo_t / S.GRID), int(hi_t / S.GRID)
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
        gt1 = [x for h in hops.get(s, ()) for x in G1.get(h, [])]
        fo = {"sub_ctrl": s == "sub-ctrl", "noq": not fwd, "t_all": (hi_k - lo_k) * S.GRID, "det": {}, "shift": {}}
        for det in (*LEVELS, *(TICKDETS if TICK else BASES)):
            sp = (sp_all.get(det) or {}).get(s)
            if sp is None:
                continue
            sp = [tuple(v[:2]) for v in sp]
            fo["det"][det] = flow_det(f, g, gt1, sp, dur, not fwd, S, T1B)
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
                t = S.flow_score(f, dur, {}, ss)
                sh["l_tp"] += t["tp"]
                sh["l_fp"] += t["fp"]
                st = [(a, b) for a, b in ss if a >= S.WARM]
                if fwd:
                    c = T1B.prec_counts(f, ss, gt1)
                    sh["g1_n"] += c["n"]
                    sh["g1_tp"] += c["g1_tp"]
                else:
                    sh["g1_n"] += len(st)
                    sh["g1_tp"] += sum(any(a <= x <= b for a, b, _q in gt1) for x, _ in st)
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
    _S = spans()


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    import b3
    lines = [x for f in (b3.STEPB, P1 / "B" / "k6-stepb.jsonl") for x in open(f) if x.strip() and '"error"' not in x[:300]]
    # weak spot random loss: the 9 nloss / neglossh step-B rows of the B4 microbenchmark list
    lines += [x for x in open(REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl")
              if x.strip() and '"error"' not in x[:300] and ("-nloss-" in x[:120] or "-neglossh-" in x[:120])]
    out = SCR / "rows.jsonl"
    tick = a[0] == "tick"
    if tick:
        keep = {json.loads(x)["run"] for x in open(HERE / "tick-rows.jsonl") if x.strip() and '"error"' not in x[:300]}
        lines = [x for x in lines if x[9:x.index('"', 9)] in keep]
        out = SCR / "rows-tick.jsonl"
    if "--only" in a:
        lines = lines[:int(a[a.index("--only") + 1])]
        out = SCR / "rows-test.jsonl"
    with Pool(jobs, initializer=init, initargs=(tick,), maxtasksperchild=40) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, lines), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)
