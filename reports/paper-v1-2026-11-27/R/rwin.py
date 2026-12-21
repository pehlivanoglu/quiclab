#!/usr/bin/env python3
"""TASK 'scoring windows of the detection measures' (Main(fork) 2026-12-01). Read only; no rule or published file changes.

    rwin.py score  --out DIR [--runs LIST] [--jobs N]   -> DIR/rwin/flows.jsonl (per run, flow, detector tallies)
    rwin.py report --out DIR [--runs LIST]              -> R/scoring-windows.md, R/fig/delay-all-cdf.{pdf,png}
    rwin.py score2 --out DIR [--runs LIST] [--jobs N]   -> DIR/rwin/flows2.jsonl (additions: time to ON, missed split,
                                                           GT-H at 0.4 / 0.6 / 1.0 s; reads the frame logs of the run
                                                           folders, read only, folder state checked)
    rwin.py report2 --out DIR [--runs LIST]             -> R/scoring-windows-2.md, R/fig/delay-all-cdf.{pdf,png} (two panels)

Inputs: the step-B rows (scoring-audit-2026-11-19/stepb/rows.jsonl: GT-L with need_path, GT3 codes, GT-Q per flow),
the corrected GT-L (D4/gtl_fix.py), the published spans (F6/rows.jsonl for 'f6:n6' = shadow_v3_n6 as frozen; the
detector pass for D1-bw, D2-gcc, D4-rfc8382), all through F6/paper_score.spans(). No run folder is read.
Run list: --runs FILE (one 'campaign/run' or 'run' per line); default = the published main list = step-B rows without
CAKE and without the S2/A1 removed runs. Flows: video flows (sub-ctrl left out). Configuration = run name without -r<k>.

Reproduction check: at PRE 1 s / POST 2 s the tallies equal the published F6 rows (DIR/f6/rows.jsonl) flow by flow.

Definitions (FLAG, defined here; today's rule = stepb_report.flow_score + d4score3.one_unit, reimplemented with the
tolerance PRE and the window end POST as parameters, nothing else changed):
  episode       corrected GT-L (a, b), a >= warm-up 5 s
  window        [a - PRE, min(b, a + POST)];  POST = None: [a - PRE, b]
  detected      an alarm start in the window (the first one is the hit); delay = max(0, hit - a) (clipped as today)
  alarm-on      an alarm span overlapping the window (held alarms count, as today)
  P rule C      starts in the union of [a - PRE, b] / (those + starts in CLEAR outside every window and episode)
  P rule O      the same with every start outside every window and episode false; FA per flow-hour of CLEAR / of all
                non-episode time (after warm-up, before the shutdown second)
  600 ms        new alarm: a start in [a - PRE, min(b, a + 0.6 s)]; on: a span overlapping that interval
  complete delay distribution: every episode; never detected = +inf; shares within X ms and within the episode
  item 4        accepted early start = a start x in [a - PRE, a) of an episode (PRE 1 s, today); GT-Q at x = x inside a
                forward GT-Q episode [t0, t1] of the flow; lasts = the union of the flow's forward GT-Q episodes (gaps
                <= 5 ms joined) covers [x, a] without a gap; reference = the same at uniformly random times in
                [a - 1 s, a) of the same episodes (1 per episode, seed crc32(run|flow))
  item 5        first alarm of an episode = the span on at a (start <= a <= end) if any, else the first start in (a, b];
                offset = its start - a; 'carried' = that start lies before the end of the flow's previous episode
"""
from __future__ import annotations

import csv
import json
import math
import sys
import zlib
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "F6"), str(P1 / "D4"), str(P1 / "B"), str(P1.parent / "paper-v1-2026-11-26" / "B3"),
                str(P1.parent / "scoring-audit-2026-11-19"), str(P1.parents[1] / "scripts")]
Q = P1.parents[1]
DETS = (("f6:n6", "Our detector"), ("D2-gcc", "GCC overuse"), ("D1-bw", "BBR bandwidth drop"), ("D4-rfc8382", "RFC 8382 test"))
TOLS = (0.0, 0.25, 0.5, 1.0, 2.0)
XS_MS = (100, 200, 300, 400, 600, 1000, 2000)
OUT = None
TEST = False
_SP = None


def cell(run):
    return run.rsplit("-r", 1)[0]


def slow(run):
    return "-sjoin-" in run or "-hjoin-" in run


# ------------------------------------------------------------------------------------------- scoring
def score_flow(f, sp, S, pre, post):
    """Tallies of one flow under window [a - pre, min(b, a + post)] (post None: b). Mirrors flow_score + one_unit."""
    starts = sorted(a for a, b in sp if a >= S.WARM)
    n = len(f["_code"])
    E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
    o = {"ep": 0, "det": 0, "aon": 0, "h600": 0, "on600": 0, "lat": [], "full": []}
    used = set()
    for a, b in E:
        o["ep"] += 1
        lo, hi = a - pre, (b if post is None else min(b, a + post))
        hit = next((x for x in starts if lo <= x <= hi), None)
        if hit is not None:
            o["det"] += 1
            o["lat"].append(round(max(0.0, hit - a), 4))
        o["full"].append(round(max(0.0, hit - a), 4) if hit is not None else None)
        o["aon"] += any(x <= hi and y >= lo for x, y in sp)
        h6 = min(b, a + 0.6)
        o["h600"] += any(lo <= x <= h6 for x in starts)
        o["on600"] += any(x <= h6 and y >= lo for x, y in sp)
        used.update(z for z in starts if lo <= z <= hi)
    fc = fo = 0
    for x in starts:
        if x in used:
            continue
        k = min(n - 1, int(x / S.GRID))
        if f["_inep"][k]:
            continue
        fo += 1
        fc += f["_code"][k] == S.CLEAR
    import d4score3 as X
    o["in"] = X.in_union(starts, [(a - pre, b) for a, b in E])
    o["fpC"], o["fpO"], o["n"] = int(fc), int(fo), len(starts)
    return o


def _union(iv, gap):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def item4(f, sp, S, rng):
    """Accepted early starts (PRE 1 s) and GT-Q at / until the episode start; reference random times."""
    fwd = [(e["t0"], e["t1"]) for e in f["gtq"] if e["dir"] == "forward"]
    U = _union(fwd, 0.005)
    E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
    starts = sorted(a for a, b in sp if a >= S.WARM)

    def at(x):
        return any(t0 <= x <= t1 for t0, t1 in fwd)

    def lasts(x, a):
        return any(u0 <= x and u1 >= a for u0, u1 in U)
    o = {"n": 0, "q_at": 0, "q_last": 0, "ref_n": 0, "ref_at": 0, "ref_last": 0, "hit_n": 0, "hit_at": 0, "hit_last": 0}
    for a, b in E:
        early = [x for x in starts if a - 1.0 <= x < a]
        for x in early:
            o["n"] += 1
            o["q_at"] += at(x)
            o["q_last"] += lasts(x, a)
        first = next((x for x in starts if a - 1.0 <= x <= min(b, a + 2.0)), None)
        if first is not None and first < a:
            o["hit_n"] += 1
            o["hit_at"] += at(first)
            o["hit_last"] += lasts(first, a)
        r = float(rng.uniform(a - 1.0, a))
        o["ref_n"] += 1
        o["ref_at"] += at(r)
        o["ref_last"] += lasts(r, a)
    return o


def item5(f, sp, S):
    E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
    out = []
    prev_end = -math.inf
    for a, b in E:
        on = [x for x, y in sp if x <= a <= y]
        if on:
            x = max(on)
        else:
            x = next((s for s, _e in sorted(sp) if a < s <= b), None)
        if x is not None:
            out.append([round(x - a, 4), bool(x < prev_end)])
        prev_end = b
    return out


def _run(line):
    import stepb_report as S
    import gtl_fix as FX
    try:
        r = json.loads(line)
        S.prep(r)
        sp_all = _SP.get((r["campaign"], r["run"]), {})
        out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "flows": {}}
        for s, f in r["flows"].items():
            if s == "sub-ctrl":
                continue
            FX.fix_flow(f, S)
            fo = {"det": {}, "clear_s": f["_calm"]["clear"], "out_s": f["_calm"]["all"]}
            for det, _n in DETS:
                sp = (sp_all.get(det) or {}).get(s)
                if sp is None:
                    continue
                sp = [tuple(v[:2]) for v in sp]
                d = {"today": score_flow(f, sp, S, 1.0, 2.0), "new": score_flow(f, sp, S, 0.5, None)}
                for p in TOLS:
                    d[f"tol{p:g}"] = score_flow(f, sp, S, p, 2.0)
                for p in (1.0,):
                    d["new_tol1"] = score_flow(f, sp, S, p, None)
                rng = np.random.default_rng(zlib.crc32(f"{r['run']}|{s}|{det}".encode()))
                d["q4"] = item4(f, sp, S, rng)
                d["off5"] = item5(f, sp, S)
                fo["det"][det] = d
            out["flows"][s] = fo
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line[:line.index(', "duration"')] + "}")["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


# ------------------------------------------------------------------------------------------- additions (score2)
# FLAG, defined here (Main(fork) additions 2026-12-01; window = the intended rule [a - 0.5 s, b]):
#   time to ON   0 if a span covers a - 0.5 s or a start lies in [a - 0.5 s, a]; else first start in (a, b] minus a;
#                never if none
#   no new alarm (no start in [a - 0.5 s, b]): 'on' = a span covers a - 0.5 s; 'after' = otherwise an alarm starts after
#                b and before the flow's next episode start (end of run for the last); 'none' = neither
#   GT-H at B    harmful episode = a frame generated in [a, b] misses B (gtq.deadline_misses, unchanged: not complete by
#                t_gen + B; sender head-dropped frames miss at t_gen + B; never-received frames only before the client
#                log's horizon); t_harm = the earliest such t_gen + B; on at harm = a span covers t_harm; lead >= x = the
#                first start in [a - PRE, b] lies >= x before t_harm. PRE 1 s (today) and 0.5 s (intended).
BUDGETS = (0.4, 0.6, 1.0)
HPRE = (0.5, 1.0)


def ton(f, sp, S):
    starts = sorted(a for a, b in sp if a >= S.WARM)
    E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
    out, miss = [], {"on": 0, "after": 0, "none": 0}
    for i, (a, b) in enumerate(E):
        lo = a - 0.5
        on0 = any(x <= lo <= y for x, y in sp)
        first = next((x for x in starts if lo <= x <= b), None)
        if on0 or (first is not None and first <= a):
            out.append(0.0)
        elif first is not None:
            out.append(round(first - a, 4))
        else:
            out.append(None)
        if first is None:
            nxt = E[i + 1][0] if i + 1 < len(E) else math.inf
            miss["on" if on0 else "after" if any(b < x < nxt for x in starts) else "none"] += 1
    return out, miss


def harm(sp, hl, S):
    st = sorted(a for a, b in sp if a >= S.WARM)
    out = {}
    for pre in HPRE:
        c = dict.fromkeys(("hon", "l05", "l1", "on0", "on0_at_harm", "l05b", "l1b"), 0)
        for th, a, b in hl:
            c["hon"] += any(x <= th <= y for x, y in sp)
            first = next((x for x in st if a - pre <= x <= b), None)
            c["l05"] += first is not None and th - first >= 0.5
            c["l1"] += first is not None and th - first >= 1.0
            # second column (FLAG): an alarm already on at a - PRE counts as leading; its time = the start of that span
            held = [x for x, y in sp if x <= a - pre <= y]
            if held:
                c["on0"] += 1
                c["on0_at_harm"] += any(x <= a - pre and y >= th for x, y in sp if x <= a - pre <= y)
            ref = min([*held, *([first] if first is not None else [])], default=None)
            c["l05b"] += ref is not None and th - ref >= 0.5
            c["l1b"] += ref is not None and th - ref >= 1.0
        out[f"{pre:g}"] = {"hn": len(hl), **c}
    return out


def _run2(line):
    import stepb_report as S
    import gtl_fix as FX
    import d4score3 as X
    import det_eval as d
    import gtq
    import k5_contrib as K
    from runpath import resolve
    try:
        r = json.loads(line)
        S.prep(r)
        rd = resolve(str(Q / ".runs" / r["campaign"] / r["run"]))
        before = K.folder_state(rd)
        run = d.Run(rd)
        frames, horizon = {}, {}
        for s in r["flows"]:
            if s == "sub-ctrl":
                continue
            try:
                fr = gtq.frame_table(run, s)
            except (OSError, KeyError):
                fr = None
            frames[s] = fr
            rv = fr["t_recv"].dropna() if fr is not None and len(fr) else []
            horizon[s] = min(run.duration - d.SHUTDOWN_S, float(rv.max())) if len(rv) else run.duration - d.SHUTDOWN_S
        if K.folder_state(rd) != before:
            raise RuntimeError("run folder changed")
        sp_all = _SP.get((r["campaign"], r["run"]), {})
        out = {"run": r["run"], "campaign": r["campaign"], "aqm": r.get("aqm"), "flows": {}}
        for s, f in r["flows"].items():
            if s == "sub-ctrl":
                continue
            FX.fix_flow(f, S)
            hl = {f"{B:g}": X.harm_eps(f["gtl"], frames[s], horizon[s], S, _GtqB(gtq, B)) for B in BUDGETS}
            fo = {"det": {}, "frames": frames[s] is not None and len(frames[s]) > 0}
            for det, _n in DETS:
                sp = (sp_all.get(det) or {}).get(s)
                if sp is None:
                    continue
                sp = [tuple(v[:2]) for v in sp]
                t, miss = ton(f, sp, S)
                fo["det"][det] = {"ton": t, "miss": miss, "h": {B: harm(sp, v, S) for B, v in hl.items()}}
            out["flows"][s] = fo
        return out
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": json.loads(line[:line.index(', "duration"')] + "}")["run"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


class _GtqB:
    """gtq with deadline_misses bound to budget B (d4score3.harm_eps calls deadline_misses(frames, 0.6, horizon))."""
    def __init__(self, gtq, B):
        self._g, self._B = gtq, B

    def deadline_misses(self, frames, _budget, horizon):
        return self._g.deadline_misses(frames, self._B, horizon)


def _init():
    global _SP
    import d4score
    d4score.SCR = OUT / "d4"                      # hardcoded /tmp path in d4score redirected (memory only)
    import paper_score
    _SP = paper_score.spans()


def runlist(path):
    """step-B lines of the run list (default: main list = step-B without CAKE and the S2/A1 removed runs)."""
    import b3
    rm = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    want = None
    if path:
        want = {x.strip() for x in open(path) if x.strip() and not x.startswith("#")}
    out = []
    for x in open(b3.STEPB):
        if not x.strip() or '"error"' in x[:300]:
            continue
        h = json.loads(x[:x.index(', "duration"')] + "}")
        if want is not None:
            if h["run"] not in want and f"{h['campaign']}/{h['run']}" not in want:
                continue
        elif h["run"] in rm or '"aqm": "cake"' in x[:400]:
            continue
        out.append(x)
    return out


def score(runs, jobs, only, fn=None, name="flows"):
    fn = fn or _run
    ls = runlist(runs)
    if only:
        ls = ls[:only]
    (OUT / "rwin").mkdir(parents=True, exist_ok=True)
    dst = OUT / "rwin" / (f"{name}-test.jsonl" if only else f"{name}.jsonl")
    print(len(ls), "runs", flush=True)
    with Pool(jobs, initializer=_init, maxtasksperchild=50) as p, dst.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(fn, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0:
                print(k, r["run"], r.get("error", ""), r.get("tb", "")[-600:], flush=True)


# ------------------------------------------------------------------------------------------- report
def check(rows):
    """today's tallies against the published F6 rows (DIR/f6/rows.jsonl), flow by flow."""
    ref = {}
    for x in open(OUT / "f6" / "rows.jsonl"):
        r = json.loads(x)
        if "error" not in r:
            ref[(r["campaign"], r["run"])] = r
    n = bad = miss = 0
    ex = []
    for r in rows:
        p = ref.get((r["campaign"], r["run"]))
        for s, fo in r["flows"].items():
            for det, d in fo["det"].items():
                q = ((p or {}).get("flows", {}).get(s, {}).get("det", {})).get(det)
                if q is None:
                    miss += 1
                    continue
                t = d["today"]
                mine = (t["ep"], t["det"], t["aon"], t["in"], t["fpC"], t["fpO"], [round(v, 3) for v in t["lat"]])
                pub = (q["ep"], q["det"], q["aon"], q["in"], q["fp"], q["fp_all"], [round(v, 3) for v in q["lat"]])
                n += 1
                if mine != pub:
                    bad += 1
                    if len(ex) < 5:
                        ex.append((r["run"], s, det, mine[:6], pub[:6]))
    return n, bad, miss, ex


def agg(rows, det, key, flt=lambda r: True):
    """per configuration sums (repetitions and flows summed) -> {cfg: dict}"""
    C = defaultdict(lambda: defaultdict(float))
    L = defaultdict(lambda: {"lat": [], "full": []})
    for r in rows:
        if not flt(r):
            continue
        c = cell(r["run"])
        for fo in r["flows"].values():
            d = fo["det"].get(det)
            if d is None:
                continue
            t = d[key]
            for k in ("ep", "det", "aon", "h600", "on600", "in", "fpC", "fpO", "n"):
                C[c][k] += t[k]
            C[c]["clear_s"] += fo["clear_s"]
            C[c]["out_s"] += fo["out_s"]
            L[c]["lat"] += t["lat"]
            L[c]["full"] += t["full"]
    return C, L


def wayA(C, L):
    def mean(v):
        v = [x for x in v if x is not None and np.isfinite(x)]
        return (float(np.mean(v)), len(v)) if v else (None, 0)
    out = {"cfg": len(C)}
    out["P_C"] = mean([c["in"] / (c["in"] + c["fpC"]) if c["n"] and c["ep"] and c["in"] + c["fpC"] else None for c in C.values()])
    out["P_O"] = mean([c["in"] / (c["in"] + c["fpO"]) if c["n"] and c["ep"] and c["in"] + c["fpO"] else None for c in C.values()])
    for k in ("det", "aon", "h600", "on600"):
        out[k] = mean([c[k] / c["ep"] if c["ep"] else None for c in C.values()])
    out["FA_C"] = mean([3600 * c["fpC"] / c["clear_s"] if c["clear_s"] else None for c in C.values()])
    out["FA_O"] = mean([3600 * c["fpO"] / c["out_s"] if c["out_s"] else None for c in C.values()])
    out["D50"] = mean([float(np.percentile(L[c]["lat"], 50)) if L[c]["lat"] else None for c in C])
    out["D90"] = mean([float(np.percentile(L[c]["lat"], 90)) if L[c]["lat"] else None for c in C])
    # complete distribution: mean over configurations of the per-configuration share detected within x
    full = {c: np.array([math.inf if v is None else v for v in L[c]["full"]]) for c in C if L[c]["full"]}
    out["n_full"] = len(full)

    srt = [(np.sort(v[np.isfinite(v)]), len(v)) for v in full.values()]

    def Fv(xs):
        """mean over configurations of the share <= x, for an array of x"""
        xs = np.asarray(xs, float)
        return np.mean([np.searchsorted(s, xs, side="right") / n for s, n in srt], axis=0) if srt else None
    out["within"] = dict(zip(XS_MS, map(float, Fv(np.array(XS_MS) / 1000)))) if full else {}
    out["within_ep"] = float(np.mean([np.mean(np.isfinite(v)) for v in full.values()])) if full else None
    grid = np.unique(np.concatenate([s for s, _n in srt])) if full else np.array([])
    cdf = Fv(grid) if len(grid) else np.array([])
    for q in (0.5, 0.9):
        i = np.where(cdf >= q - 1e-12)[0]
        out[f"Q{int(q * 100)}"] = float(grid[i[0]]) if len(i) else "not reached"
    out["_cdf"] = (grid, cdf)
    pooled = np.concatenate(list(full.values())) if full else np.array([])
    out["pooled"] = {x: float(np.mean(pooled <= x / 1000)) for x in XS_MS} if len(pooled) else {}
    for q in (0.5, 0.9):
        out[f"pQ{int(q * 100)}"] = float(np.quantile(pooled, q)) if len(pooled) and np.mean(np.isfinite(pooled)) >= q else "not reached"
    return out


def fmt(v, k):
    if isinstance(v, tuple):
        v, n = v
    if v is None:
        return "-"
    if isinstance(v, str):
        return v
    if k in ("D50", "D90", "Q50", "Q90", "pQ50", "pQ90"):
        return f"{1000 * v:.0f}"
    if k.startswith("FA"):
        return f"{v:.2f}"
    return f"{v:.3f}"


def report(runs):
    rows = [json.loads(x) for x in open(OUT / "rwin" / ("flows-test.jsonl" if TEST else "flows.jsonl"))]
    err = [r["run"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    want = {json.loads(x[:x.index(', "duration"')] + "}")["run"] for x in runlist(runs)}
    rows = [r for r in rows if r["run"] in want]
    if TEST:
        want = {r["run"] for r in rows}
    n, bad, miss, ex = check(rows)
    queues = ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")
    groups = [("all", lambda r: True)] + [(q, (lambda q: lambda r: r["aqm"] == q)(q)) for q in queues]
    L = ["# Scoring windows of the detection measures (items 2-5)", "",
         f"Runs: {len(rows)} ({len({cell(r['run']) for r in rows})} configurations); errors: {', '.join(err) or 'none'}. Video flows (sub-ctrl out). "
         "Way A: each configuration's repetitions and flows summed, then the mean over configurations. Definitions: R/rwin.py docstring. "
         "All values measured [M] unless marked [R].", "",
         f"Reproduction check (PRE 1 s, POST 2 s against F6/rows.jsonl): {n} flow x detector rows, {bad} differ, {miss} without a published row."
         + (f" Examples: {ex}" if ex else ""), ""]
    # item 2
    L += ["## Item 2. Intended rules against today's", "",
          "today = [a - 1 s, min(b, a + 2 s)]; new = [a - 0.5 s, b]; 'new, 1 s' = [a - 1 s, b] (the end change alone). "
          "P / FA follow from the window: a start in a window is not a false alarm.", ""]
    hdr = "| detector | group | rule | cfg | P rule C | P rule O | onset R | alarm-on R | new alarm <= 600 ms | on <= 600 ms | delay p50 / p90 ms (detected) | FA C | FA O |"
    L += [hdr, "|" + "---|" * 13]
    allA = {}
    for det, name in DETS:
        for gname, flt in groups:
            for key, lab in (("today", "today"), ("new", "new"), ("new_tol1", "new, 1 s")):
                C, Ls = agg(rows, det, key, flt)
                if not C:
                    continue
                A = wayA(C, Ls)
                allA[(det, gname, key)] = A
                L.append(f"| {name} | {gname} | {lab} | {A['cfg']} | {fmt(A['P_C'], 'P')} | {fmt(A['P_O'], 'P')} | {fmt(A['det'], 'R')} | {fmt(A['aon'], 'R')} | "
                         f"{fmt(A['h600'], 'R')} | {fmt(A['on600'], 'R')} | {fmt(A['D50'], 'D50')} / {fmt(A['D90'], 'D90')} | {fmt(A['FA_C'], 'FA')} | {fmt(A['FA_O'], 'FA')} |")
    L += ["", "### Complete delay distribution (every episode; never detected counts as not detected)", "",
          "Share = mean over configurations of the share of the configuration's episodes with a new alarm within X (delay clipped at 0). "
          "p50 / p90 = where that mean curve reaches 0.5 / 0.9 ('not reached' if it stays below). Pooled (every episode weight 1) beside.", "",
          "| detector | group | rule | " + " | ".join(f"<= {x} ms" for x in XS_MS) + " | within the episode | p50 ms | p90 ms | pooled p50 / p90 ms |",
          "|" + "---|" * (len(XS_MS) + 7)]
    for det, name in DETS:
        for gname, _f in groups:
            for key, lab in (("today", "today"), ("new", "new")):
                A = allA.get((det, gname, key))
                if not A or not A["n_full"]:
                    continue
                L.append(f"| {name} | {gname} | {lab} | " + " | ".join(f"{A['within'][x]:.3f}" for x in XS_MS) + f" | {A['within_ep']:.3f} | "
                         f"{fmt(A['Q50'], 'Q50')} | {fmt(A['Q90'], 'Q90')} | {fmt(A['pQ50'], 'pQ50')} / {fmt(A['pQ90'], 'pQ90')} |")
    # item 3
    L += ["", "## Item 3. Today's measures against the tolerance before an episode (window end min(b, a + 2 s) kept)", "",
          "| detector | group | tolerance s | P rule C | P rule O | onset R | alarm-on R | FA C | FA O |", "|" + "---|" * 9]
    for det, name in DETS:
        for gname, flt in groups:
            for p in TOLS:
                C, Ls = agg(rows, det, f"tol{p:g}", flt)
                if not C:
                    continue
                A = wayA(C, Ls)
                L.append(f"| {name} | {gname} | {p:g} | {fmt(A['P_C'], 'P')} | {fmt(A['P_O'], 'P')} | {fmt(A['det'], 'R')} | {fmt(A['aon'], 'R')} | "
                         f"{fmt(A['FA_C'], 'FA')} | {fmt(A['FA_O'], 'FA')} |")
    # item 4
    L += ["", "## Item 4. Accepted early starts (in [a - 1 s, a)) and GT-Q on the client's path", "",
          "Pooled counts over the group (an early start is rare per configuration, so no way A here). 'hit' = the episode's first start in "
          "today's window, when it is early. Reference = one random time in [a - 1 s, a) per episode.", "",
          "| detector | group | early starts | GT-Q at start | GT-Q lasts to a | early hits | hit: GT-Q at | hit: lasts | reference n | ref: GT-Q at | ref: lasts |",
          "|" + "---|" * 11]
    for det, name in DETS:
        for gname, flt in groups:
            s = defaultdict(int)
            for r in rows:
                if flt(r):
                    for fo in r["flows"].values():
                        d = fo["det"].get(det)
                        if d:
                            for k, v in d["q4"].items():
                                s[k] += v
            if not s["ref_n"]:
                continue
            sh = lambda a, b: f"{s[a] / s[b]:.3f}" if s[b] else "-"  # noqa: E731
            L.append(f"| {name} | {gname} | {s['n']} | {sh('q_at', 'n')} | {sh('q_last', 'n')} | {s['hit_n']} | {sh('hit_at', 'hit_n')} | {sh('hit_last', 'hit_n')} | "
                     f"{s['ref_n']} | {sh('ref_at', 'ref_n')} | {sh('ref_last', 'ref_n')} |")
    # item 5
    L += ["", "## Item 5. First alarm start minus episode start (s), episodes with an alarm", "",
          "Pooled over the group's episodes. 'carried' = the alarm started before the end of the flow's previous episode.", "",
          "| detector | group | episodes | p5 | p25 | p50 | p75 | p95 | < 0 | < -0.5 s | < -1 s | carried |", "|" + "---|" * 12]
    g5 = groups + [("slow rise (sjoin / hjoin)", lambda r: slow(r["run"])), ("without slow rise", lambda r: not slow(r["run"]))]
    for det, name in DETS:
        for gname, flt in g5:
            v = [o for r in rows if flt(r) for fo in r["flows"].values() if fo["det"].get(det) for o in fo["det"][det]["off5"]]
            if not v:
                continue
            x = np.array([o[0] for o in v])
            c = np.array([o[1] for o in v])
            pc = np.percentile(x, [5, 25, 50, 75, 95])
            L.append(f"| {name} | {gname} | {len(x)} | " + " | ".join(f"{p:.2f}" for p in pc) +
                     f" | {np.mean(x < 0):.3f} | {np.mean(x < -0.5):.3f} | {np.mean(x < -1):.3f} | {np.mean(c):.3f} |")
    L.append("")
    print("\n".join(L))
    if TEST:
        return
    (HERE / "scoring-windows.md").write_text("\n".join(L) + "\n")
    plot(allA)


def dist(lists, xs):
    """way A over configurations: lists = {cfg: [time s or None]}; -> shares at xs (s), within the episode, p50, p90, cdf"""
    srt = [(np.sort(np.array([v for v in L if v is not None], float)), len(L)) for L in lists.values() if L]
    if not srt:
        return None

    def Fv(x):
        return np.mean([np.searchsorted(s, np.asarray(x, float), side="right") / n for s, n in srt], axis=0)
    o = {"cfg": len(srt), "at": dict(zip(xs, map(float, Fv(np.array(xs))))),
         "ep": float(np.mean([len(s) / n for s, n in srt]))}
    grid = np.unique(np.concatenate([s for s, _n in srt]))
    cdf = Fv(grid) if len(grid) else np.array([])
    for q in (0.5, 0.9):
        i = np.where(cdf >= q - 1e-12)[0]
        o[f"Q{int(q * 100)}"] = float(grid[i[0]]) if len(i) else None
    o["cdf"] = (grid, cdf)
    return o


def report2(runs):
    want = {json.loads(x[:x.index(', "duration"')] + "}")["run"] for x in runlist(runs)}
    R1 = {r["run"]: r for r in map(json.loads, open(OUT / "rwin" / "flows.jsonl")) if "error" not in r and r["run"] in want}
    rows2 = [json.loads(x) for x in open(OUT / "rwin" / ("flows2-test.jsonl" if TEST else "flows2.jsonl"))]
    err = [r["run"] for r in rows2 if "error" in r]
    rows2 = [r for r in rows2 if "error" not in r and (TEST or r["run"] in want)]
    queues = ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")
    G = [("all", lambda r: True)] + [(q, (lambda q: lambda r: r["aqm"] == q)(q)) for q in queues]
    fmtms = lambda v: "not reached" if v is None else f"{1000 * v:.0f}"  # noqa: E731

    def lists(det, flt, src):
        out = defaultdict(list)
        for r in rows2:
            if not flt(r):
                continue
            for s, fo in r["flows"].items():
                if det not in fo["det"]:
                    continue
                if src == "on":
                    out[cell(r["run"])] += fo["det"][det]["ton"]
                else:
                    out[cell(r["run"])] += R1[r["run"]]["flows"][s]["det"][det]["new"]["full"]
        return out
    # harm reproduction check: B 0.6, PRE 1 against the published rows
    ref = {}
    for x in open(OUT / "f6" / "rows.jsonl"):
        q = json.loads(x)
        if "error" not in q:
            ref[(q["campaign"], q["run"])] = q
    n = bad = 0
    ex = []
    for r in rows2:
        p = ref.get((r["campaign"], r["run"]), {})
        for s, fo in r["flows"].items():
            for det, d in fo["det"].items():
                q = p.get("flows", {}).get(s, {}).get("det", {}).get(det)
                if q is None:
                    continue
                h = d["h"]["0.6"]["1"]
                n += 1
                if (h["hn"], h["hon"], h["l05"], h["l1"]) != (q["hl"]["hn"], q["hl"]["hon"], q["hl"]["lead"][2], q["hl"]["lead"][3]):
                    bad += 1
                    if len(ex) < 5:
                        ex.append((r["run"], s, det, h, q["hl"]))
    XS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.6, 1.0, 2.0)
    L = ["# Scoring windows, additions (intended rule: tolerance 0.5 s, window to the end of the period)", "",
         f"Runs: {len(rows2)} ({len({cell(r['run']) for r in rows2})} configurations); errors: {', '.join(err) or 'none'}. Video flows. "
         "Way A (configuration: repetitions and flows summed; mean over configurations) unless 'pooled'. Definitions: R/rwin.py "
         "(additions block). Measured [M].", "",
         f"GT-H reproduction check (B 0.6 s, PRE 1 s against F6/rows.jsonl): {n} flow x detector rows, {bad} differ." + (f" {ex}" if ex else ""), "",
         "## 1. Time until an alarm is ON, every period (never = not detected)", "",
         "| detector | group | slow rise | cfg | " + " | ".join(f"<= {int(x * 1000)} ms" for x in XS) + " | within the period | p50 ms | p90 ms |",
         "|" + "---|" * (len(XS) + 7)]
    D = {}
    for det, name in DETS:
        for gname, flt in G:
            for sr, f2 in (("in", lambda r: True), ("out", lambda r: not slow(r["run"]))):
                o = dist(lists(det, (lambda flt, f2: lambda r: flt(r) and f2(r))(flt, f2), "on"), XS)
                if not o:
                    continue
                D[(det, gname, sr, "on")] = o
                L.append(f"| {name} | {gname} | {sr} | {o['cfg']} | " + " | ".join(f"{o['at'][x]:.3f}" for x in XS) +
                         f" | {o['ep']:.3f} | {fmtms(o['Q50'])} | {fmtms(o['Q90'])} |")
    # 2. ours: periods without a new alarm
    L += ["", "## 2. Our detector: periods without a new alarm in [a - 0.5 s, b]", "",
          "Share of all periods (way A; pooled beside). 'on' = an alarm already on at a - 0.5 s; 'after' = the first alarm starts after "
          "the period (before the next one); 'none' = no alarm.", "",
          "| group | cfg | no new alarm | already on | after the period | none | pooled: no new / on / after / none |", "|---|---|---|---|---|---|---|"]
    for gname, flt in G + [("without slow rise", lambda r: not slow(r["run"])), ("slow rise", lambda r: slow(r["run"]))]:
        C = defaultdict(lambda: defaultdict(int))
        for r in rows2:
            if flt(r):
                for fo in r["flows"].values():
                    d = fo["det"].get("f6:n6")
                    if d:
                        c = C[cell(r["run"])]
                        c["ep"] += len(d["ton"])
                        for k, v in d["miss"].items():
                            c[k] += v
        C = {k: v for k, v in C.items() if v["ep"]}
        if not C:
            continue
        m = lambda k: float(np.mean([c[k] / c["ep"] for c in C.values()]))  # noqa: E731
        tot = {k: sum(c[k] for c in C.values()) for k in ("ep", "on", "after", "none")}
        nn = tot["on"] + tot["after"] + tot["none"]
        L.append(f"| {gname} | {len(C)} | {m('on') + m('after') + m('none'):.3f} | {m('on'):.3f} | {m('after'):.3f} | {m('none'):.3f} | "
                 f"{nn / tot['ep']:.3f} / {tot['on'] / tot['ep']:.3f} / {tot['after'] / tot['ep']:.3f} / {tot['none'] / tot['ep']:.3f} |")
    # 3a
    L += ["", "## 3a. Playout budgets: alarm on / new alarm within 400, 600, 1,000 ms (every period, intended rule)", "",
          "| detector | group | on <= 400 | on <= 600 | on <= 1000 | new <= 400 | new <= 600 | new <= 1000 |", "|---|---|---|---|---|---|---|---|"]
    for det, name in DETS:
        for gname, flt in G:
            on, nw = D.get((det, gname, "in", "on")), dist(lists(det, flt, "new"), XS)
            if not on or not nw:
                continue
            D[(det, gname, "in", "new")] = nw
            L.append(f"| {name} | {gname} | " + " | ".join(f"{on['at'][x]:.3f}" for x in (0.4, 0.6, 1.0)) + " | " +
                     " | ".join(f"{nw['at'][x]:.3f}" for x in (0.4, 0.6, 1.0)) + " |")
    # 3b
    L += ["", "## 3b. GT-H at budgets 0.4 / 0.6 / 1.0 s", "",
          "harmful = share of periods with a frame generated in [a, b] that misses the budget (way A over configurations). "
          "on at harm, lead >= 0.5 s, lead >= 1 s = shares of the harmful periods (way A over configurations with a harmful period). "
          "Lead from the first start in [a - PRE, b]; PRE 0.5 s (intended) and 1 s (today).", "",
          "Second column (b): an alarm already on at a - PRE counts as leading, timed from the start of that span. 'already on' = share of the "
          "harmful periods with an alarm on at a - PRE; 'still on at harm' = share of those whose span lasts to t_harm.", "",
          "| detector | group | budget s | PRE s | cfg | harmful | on at harm | lead >= 0.5 s | lead >= 1 s | lead >= 0.5 s (b) | lead >= 1 s (b) | already on | still on at harm |",
          "|" + "---|" * 13]
    for det, name in DETS:
        for gname, flt in G:
            for B in ("0.4", "0.6", "1"):
                for pre in ("0.5", "1"):
                    C = defaultdict(lambda: defaultdict(int))
                    for r in rows2:
                        if flt(r):
                            for fo in r["flows"].values():
                                d = fo["det"].get(det)
                                if d:
                                    c = C[cell(r["run"])]
                                    c["ep"] += len(d["ton"])
                                    for k, v in d["h"][B][pre].items():
                                        c[k] += v
                    C = {k: v for k, v in C.items() if v["ep"]}
                    if not C:
                        continue
                    hc = [c for c in C.values() if c["hn"]]
                    sh = lambda k: f"{np.mean([c[k] / c['hn'] for c in hc]):.3f}" if hc else "-"  # noqa: E731
                    n0 = sum(c["on0"] for c in hc)
                    still = f"{sum(c['on0_at_harm'] for c in hc) / n0:.3f} (pooled)" if n0 else "-"
                    L.append(f"| {name} | {gname} | {B} | {pre} | {len(C)} | {np.mean([c['hn'] / c['ep'] for c in C.values()]):.3f} | "
                             f"{sh('hon')} | {sh('l05')} | {sh('l1')} | {sh('l05b')} | {sh('l1b')} | {sh('on0')} | {still} |")
    L.append("")
    print("\n".join(L))
    if TEST:
        return
    (HERE / "scoring-windows-2.md").write_text("\n".join(L) + "\n")
    plot2(D)


def plot2(D):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rfig
    rfig.setup()
    fig, axs = plt.subplots(1, 2, figsize=(2 * rfig.W, rfig.H), sharey=True)
    for ax, key, title in ((axs[0], "new", "New alarm"), (axs[1], "on", "Alarm on")):
        for det, _name in DETS:
            o = D.get((det, "all", "in", key))
            if not o or not len(o["cdf"][0]):
                continue
            g, c = o["cdf"]
            ax.step(np.concatenate(([0.0], g)), np.concatenate(([0.0], c)), where="post", label=rfig.NAMES[det], **rfig.STYLE[det])
        for b in (0.4, 0.6, 1.0):
            ax.axvline(b, color="0.7", lw=0.5, ls=(0, (2, 2)))
        ax.set_xlim(0, 3.0)
        ax.set_ylim(0, 1.0)
        ax.set_xlabel("Time after the period start (s)")
        ax.text(0.02, 0.97, title, transform=ax.transAxes, va="top", fontsize=7.5)
        ax.grid(True, color="0.85", lw=0.4)
    axs[0].set_ylabel("Share of all periods\n(configurations weighted equally)")
    axs[1].legend(loc="lower right", frameon=False)
    fig.tight_layout(pad=0.3)
    (HERE / "fig").mkdir(exist_ok=True)
    fig.savefig(HERE / "fig" / "delay-all-cdf.pdf")
    fig.savefig(HERE / "fig" / "delay-all-cdf.png", dpi=200)
    print("wrote", HERE / "fig" / "delay-all-cdf.pdf")


def plot(allA):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rfig
    rfig.setup()
    fig, ax = plt.subplots(figsize=(rfig.W, rfig.H))
    for det, _name in DETS:
        A = allA.get((det, "all", "new"))
        if not A or not len(A["_cdf"][0]):
            continue
        g, c = A["_cdf"]
        ax.step(np.concatenate(([0.0], g)), np.concatenate(([0.0], c)), where="post", label=rfig.NAMES[det], **rfig.STYLE[det])
    ax.axvline(0.6, color="0.6", lw=0.6, ls=(0, (2, 2)))
    ax.set_xlim(0, 3.0)
    ax.set_ylim(0, 1.0)
    ax.set_xlabel("Time after the episode start (s)")
    ax.set_ylabel("Share of all episodes detected\n(configurations weighted equally)")
    ax.grid(True, color="0.85", lw=0.4)
    ax.legend(loc="lower right", frameon=False)
    fig.tight_layout(pad=0.3)
    (HERE / "fig").mkdir(exist_ok=True)
    fig.savefig(HERE / "fig" / "delay-all-cdf.pdf")
    fig.savefig(HERE / "fig" / "delay-all-cdf.png", dpi=200)
    print("wrote", HERE / "fig" / "delay-all-cdf.pdf")


if __name__ == "__main__":
    a = sys.argv[1:]
    OUT = Path(a[a.index("--out") + 1]).resolve()
    assert not str(OUT).startswith(("/tmp", str(Q.resolve()))), "output must be outside /tmp and quiclab"
    runs = a[a.index("--runs") + 1] if "--runs" in a else None
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = int(a[a.index("--only") + 1]) if "--only" in a else 0
    TEST = bool(only)
    if a[0] == "score":
        score(runs, jobs, only)
    elif a[0] == "score2":
        score(runs, jobs, only, _run2, "flows2")
    elif a[0] == "report2":
        report2(runs)
    else:
        report(runs)
