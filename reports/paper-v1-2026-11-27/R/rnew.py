#!/usr/bin/env python3
"""Detection measures under the confirmed scoring rule, on the re-frozen detector (2026-12-01) and the final lists
(Main(fork) task 2026-12-01). Read only on run folders (folder state checked); nothing frozen changes.

    rnew.py score  --out DIR [--list CSV] [--jobs N] [--only K]   Part 1 per-flow tallies   -> DIR/rnew/flows.jsonl
    rnew.py report --out DIR [--list CSV]                        -> R/scoring-new-detector.md, R/fig/time-to-on-new.{pdf,png}
    rnew.py calmbase --out DIR [--list CSV] [--jobs N]            baselines for list runs without any baseline row
                                                                 (cfgscore._detbase unchanged) -> DIR/rnew/detbase-calm.jsonl
    rnew.py spans  --out DIR [--list CSV] [--jobs N] [--only K]   Part 2 layer 1: variant and level spans
                                                                 -> DIR/rnew/parts-spans.jsonl
    rnew.py pscore --out DIR [--list CSV] [--jobs N] [--only K]   Part 2 per-flow tallies   -> DIR/rnew/parts-flows.jsonl
    rnew.py preport --out DIR [--list CSV]                       -> R/parts-new-detector.md, R/fig/level-curve-new.{pdf,png}

Every stage is resume-safe and keyed by (campaign, run): a rerun after K7 adds only the new runs.

Inputs (Main's message 2026-12-01; nothing of the old published spans is read):
  list       R/lists-final.csv, D == True (detection list). fa_only == True: false-alarm measures only.
  ours       DIR/rescore/spans.jsonl key "n6" (current code, G 72, 33 ms, counted packets)
  baselines  quiclab/reports/detpass-2026-11-21/rows/rows.jsonl, then DIR/rescore/detbase.jsonl, then DIR/rnew/detbase-calm.jsonl
             (keys D1-bw, D2-gcc, D4-rfc8382; D1-bw absent on Copa). 'score' re-scores runs whose row lacks a detector that
             now has spans (old file kept once as flows.pre-calmbase.jsonl).
  truth      step-B rows, in this order (cfgscore.no_stepb): scoring-audit-2026-11-19/stepb/rows.jsonl,
             B/k6-stepb.jsonl, paper-v1-2026-11-26/B4/rows.jsonl, DIR/rescore/stepb9.jsonl. Runs of the list without a
             step-B row (false-alarm-only runs): GT-L from the run folder as rescore._calm does (gt3 source B,
             need_path, chains merged).
  run folder (read only): frame logs (GT-H), truth/gt1.csv + v3-plan.json + link delays (GT1 precision).
Configuration: R/cfg.py cfg_of. Queue and controller: the list's columns 'queue' and 'cc'. Slow rise: configurations
with -sjoin- or -hjoin-.

Measures (main rule, user 2026-12-01; R/rwin.py functions reused unchanged):
  window      [a - 0.5 s, b] of a corrected GT-L period (a >= 5 s)
  P rule C/O  starts in the union of [a - 0.5 s, b] / (those + false starts in CLEAR / outside every period)
  P vs GT-Q   stepb_report.gtq_score: merged starts inside a GT-Q collar / merged starts (gray ignored)
  P vs GT1    start inside [s - T_f, e + R_h + T_f] of a GT1 episode on the path (d4score3 rule) / starts
  new alarm   share of periods with a start in the window; alarm on = a span overlapping the window
  time to ON  rwin.ton: 0 if on at a - 0.5 s or a start in [a - 0.5 s, a]; else first start in (a, b] - a; never
  FA C / O    false starts per CLEAR flow-hour / per flow-hour outside periods; over event and false-alarm-only runs;
              every FA value is printed with its configuration count; the report checks that ours, GCC overuse and the
              RFC 8382 test cover the same configurations and BBR bandwidth drop the same without Copa
  GT-H at B   rwin.harm (B 0.4 / 0.6 / 1.0 s, PRE 0.5 s): harmful share, alarm on at harm, lead (b) >= 0.5 / 1 s
              (an alarm already on at a - 0.5 s counts as leading, timed from its start), 'already on', 'still on at harm'
  old rule    [a - 1 s, min(b, a + 2 s)], for comparison only: onset R, delay p50 / p90 of detected periods, P rule C
Way A: per configuration the repetitions and flows are summed, then the mean over configurations; video flows only.
Part 2 detectors (current code, fresh ticks as rescore._spans, F6/f6pass.spans_of reused): n6 (check = rescore n6),
noF2 (without slope), noloss (without loss rate), noF1 (without queueing delay), nomask (without BBR phase rule),
cap2h / cap8h (cap of g at 2 h / 8 h), levels L3 L4 L5 L7 L8 L10 L12 (G = 12 n; L6 = n6).
"""
from __future__ import annotations

import csv
import json
import math
import shutil
import sys
import tempfile
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = P1.parent
Q = P1.parents[1]
sys.path[:0] = [str(HERE), str(P1 / "F6"), str(P1 / "D4"), str(P1 / "B"), str(REP / "paper-v1-2026-11-26" / "B3"),
                str(REP / "scoring-audit-2026-11-19"), str(REP / "k5-contrib-2026-11-19"), str(REP), str(Q / "scripts")]
import rwin as W  # noqa: E402

DETS = (("f6:n6", "Our detector"), ("D2-gcc", "GCC overuse"), ("D1-bw", "BBR bandwidth drop"), ("D4-rfc8382", "RFC 8382 test"))
BASE = ("D1-bw", "D2-gcc", "D4-rfc8382")
PARTS = (("n6", "detector (n = 6)"), ("noF2", "without the slope"), ("noloss", "without the loss rate"),
         ("noF1", "without the queueing delay"), ("nomask", "without the BBR phase rule"), ("cap2h", "cap of g at 2h"),
         ("cap8h", "cap of g at 8h"))
LEVELS = (3, 4, 5, 6, 7, 8, 10, 12)
BUDGETS = ("0.4", "0.6", "1")
OUT = None
LIST = HERE / "lists-final.csv"
_SP = None
_DETS = None


def jl(p):
    p = Path(p)
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip() and '"error"' not in x[:300]] if p.exists() else []


def cfg_of(run):
    import re
    return re.sub(r"-r\d+(\.a\d+)?$", "", run)


def slow(run):
    return "-sjoin-" in run or "-hjoin-" in run


def plist():
    return [r for r in csv.DictReader(open(LIST)) if r["D"] == "True"]


def stepb_lines():
    import b3
    out = {}
    for f in (b3.STEPB, P1 / "B" / "k6-stepb.jsonl", REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl", OUT / "rescore" / "stepb9.jsonl"):
        if not Path(f).exists():
            continue
        for x in open(f):
            if x.strip() and '"error"' not in x[:300]:
                h = json.loads(x[:x.index(', "duration"')] + "}")
                out.setdefault((h["campaign"], h["run"]), x)
    return out


def spans_new():
    S = defaultdict(dict)
    for r in jl(OUT / "rescore" / "spans.jsonl"):
        S[(r["campaign"], r["run"])]["f6:n6"] = r["spans"]["n6"]
    camp = {(r["run"]): r["campaign"] for r in plist()}
    for r in jl(REP / "detpass-2026-11-21" / "rows" / "rows.jsonl"):
        k = (r.get("campaign") or camp.get(r["run"]), r["run"])
        for b in BASE:
            if b in r["spans"]:
                S[k].setdefault(b, r["spans"][b])
    for f in (OUT / "rescore" / "detbase.jsonl", OUT / "rnew" / "detbase-calm.jsonl"):
        for r in jl(f):
            for b in BASE:
                if b in r.get("spans", {}):
                    S[(r["campaign"], r["run"])][b] = r["spans"][b]
    return S


def _calmbase(it):
    import traceback
    try:
        import cfgscore as C
        return C._detbase(it)
    except Exception as e:  # noqa: BLE001
        return {"run": it["run"], "campaign": it["campaign"], "error": repr(e), "tb": traceback.format_exc()}


def calmbase(jobs):
    """baselines (cfgscore._detbase, unchanged) for list runs that have no baseline row in any source"""
    S = spans_new()
    dst = OUT / "rnew" / "detbase-calm.jsonl"
    if dst.exists():
        good = [x for x in dst.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        dst.write_text("".join(x + "\n" for x in good))
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "family": r.get("family", "")}
           for r in plist() if not any(b in S.get((r["campaign"], r["run"]), {}) for b in BASE)]
    print(f"{time.strftime('%T')} {dst.name}: {len(its)} to do", flush=True)
    with Pool(jobs, maxtasksperchild=20) as p, dst.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(_calmbase, its), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if "error" in r or k % 20 == 0 or k == len(its):
                print(f"{time.strftime('%T')}   {k}/{len(its)} {r['run']} {r.get('error', '')} {r.get('tb', '')[-500:]}", flush=True)


def drop_stale(dst):
    """remove rows whose flows lack a detector that now has spans (they are scored again)"""
    if not dst.exists():
        return
    S = spans_new()
    keep, stale = [], 0
    for x in dst.read_text().splitlines():
        if not x.strip():
            continue
        r = json.loads(x)
        have = set().union(*[fo["det"] for fo in r.get("flows", {}).values()]) if r.get("flows") else set()
        if "error" not in r and set(S.get((r["campaign"], r["run"]), {})) - have:
            stale += 1
            continue
        keep.append(x)
    if stale:
        bak = dst.with_name(dst.stem + ".pre-calmbase.jsonl")
        if not bak.exists():
            shutil.copyfile(dst, bak)
        dst.write_text("".join(x + "\n" for x in keep))
    print(f"{time.strftime('%T')} {dst.name}: {stale} stale rows removed (new baseline spans)", flush=True)


def spans_parts():
    S = defaultdict(dict)
    for r in jl(OUT / "rnew" / "parts-spans.jsonl"):
        S[(r["campaign"], r["run"])].update(r["spans"])
    return S


# ------------------------------------------------------------------------------------------- per-run tallies
def flow_tallies(f, sp, S, g1w, hl):
    import d4score3 as X
    st = sorted(a for a, b in sp if a >= S.WARM)
    m = W.score_flow(f, sp, S, 0.5, None)
    o = W.score_flow(f, sp, S, 1.0, 2.0)
    ton, miss = W.ton(f, sp, S)
    d = {"main": {k: m[k] for k in ("ep", "det", "aon", "in", "fpC", "fpO", "n")},
         "old": {"ep": o["ep"], "det": o["det"], "in": o["in"], "fpC": o["fpC"], "lat": o["lat"]},
         "ton": ton, "miss": miss}
    if g1w is not None:
        d["g1r"] = X.in_union(st, g1w)
        q = S.gtq_score(f, {}, sp)
        d["gq"] = [int(q.get("alarms", 0)), int(q.get("matched", 0)), int(q.get("fp", 0))]
    if hl is not None:
        d["h"] = {B: W.harm(sp, v, S)["0.5"] for B, v in hl.items()}
    return d


def _truth_from_folder(run, S):
    """GT-L of a run without a step-B row, as rescore._calm (gt3 source B, need_path, chains merged)."""
    import gt3
    import gtl_fix as FX
    eb, lb = gt3.run_truth(run, gt3.Params(), source="B")
    view = gt3.view_of(run, eb, lb, need_path=True)
    lo_k, hi_k = int(S.WARM / S.GRID), int((run.duration - S.SHUT) / S.GRID)
    flows = {}
    for s, (E, code) in view.items():
        if s == "sub-ctrl":
            continue
        eps, _ab = FX.merge([(a, b) for a, b in E])
        n = len(code)
        inep = np.zeros(n, bool)
        for a, b in eps:
            if a >= S.WARM:
                inep[int(a / S.GRID):int(b / S.GRID) + 1] = True
        flows[s] = {"gtl": eps, "_code": code, "_inep": inep,
                    "_calm": {"clear": float((code[lo_k:hi_k] == S.CLEAR).sum()) * S.GRID, "all": float((~inep[lo_k:hi_k]).sum()) * S.GRID}}
    return flows


def _run(it):
    import stepb_report as S
    import gtl_fix as FX
    import d4score3 as X
    import det_eval as d
    import gt1 as GT1
    import gtq
    import k5_contrib as K
    from runpath import resolve
    S.PRE, S.POST = 1.0, 2.0                      # the module defaults; rwin.score_flow passes its windows explicitly
    rd = resolve(str(Q / it["rel"]))
    before = K.folder_state(rd)
    run = d.Run(rd)
    line = _LINES.get((it["campaign"], it["run"]))
    ev = not it["fa_only"]
    if line is not None:
        r = json.loads(line)
        S.prep(r)
        flows = {}
        for s, f in r["flows"].items():
            if s == "sub-ctrl":
                continue
            FX.fix_flow(f, S)
            flows[s] = f
        src = "stepb"
    else:
        flows = _truth_from_folder(run, S)
        src = "folder"
    g1w, hl = {}, {}
    if ev:
        plan = json.loads((rd / "v3-plan.json").read_text())
        hops, R_h = defaultdict(set), {}
        rtt = GT1.base_rtts(run)
        for e in plan["egress"].values():
            R_h[e["hop"]] = max((rtt.get(c, 0.0) for c in e["clients"]), default=0.0)
            for c in e["clients"]:
                hops[c].add(e["hop"])
        G1 = defaultdict(list)
        if (rd / "truth" / "gt1.csv").exists():
            for x in csv.DictReader(open(rd / "truth" / "gt1.csv")):
                G1[x["hop"]].append((float(x["start_s"]), float(x["end_s"])))
        Tf = 1.0 / run.topology["publishers"][run.pub].get("fps", 30)
        for s, f in flows.items():
            g1w[s] = [(a - Tf, b + R_h.get(h, 0.0) + Tf) for h in hops.get(s, ()) for a, b in G1.get(h, [])]
            try:
                fr = gtq.frame_table(run, s)
            except (OSError, KeyError):
                fr = None
            rv = fr["t_recv"].dropna() if fr is not None and len(fr) else []
            hz = min(run.duration - d.SHUTDOWN_S, float(rv.max())) if len(rv) else run.duration - d.SHUTDOWN_S
            hl[s] = {B: X.harm_eps(f["gtl"], fr, hz, S, W._GtqB(gtq, float(B))) for B in BUDGETS}
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    sp_all = _SP.get((it["campaign"], it["run"]), {})
    out = {"run": it["run"], "campaign": it["campaign"], "fa_only": it["fa_only"], "src": src, "flows": {}}
    for s, f in flows.items():
        fo = {"clear_s": f["_calm"]["clear"], "out_s": f["_calm"]["all"], "det": {}}
        for det in _DETS:
            sp = (sp_all.get(det) or {}).get(s)
            if sp is None:
                continue
            sp = [tuple(v[:2]) for v in sp]
            fo["det"][det] = flow_tallies(f, sp, S, g1w.get(s) if ev else None, hl.get(s) if ev else None)
        out["flows"][s] = fo
    return out


def run_w(it):
    try:
        return _run(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "campaign": it["campaign"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


_LINES = None


def _init(kind):
    global _SP, _LINES, _DETS
    import d4score
    d4score.SCR = OUT / "d4"                      # hardcoded /tmp path in d4score redirected (memory only)
    _LINES = stepb_lines()
    if kind == "parts":
        _SP = spans_parts()
        _DETS = tuple(p for p, _n in PARTS) + tuple(f"L{n}" for n in LEVELS if n != 6)
    else:
        _SP = spans_new()
        _DETS = tuple(d for d, _n in DETS)


def items(only, need):
    """list runs whose inputs exist (need: set of (campaign, run) with spans)"""
    its = [{"campaign": r["campaign"], "run": r["run"], "rel": f".runs/{r['campaign']}/{r['run']}", "fa_only": r["fa_only"] == "True"}
           for r in plist()]
    its = [i for i in its if (i["campaign"], i["run"]) in need]
    return its[:only] if only else its


def pool(fn, its, jobs, dst, kind):
    done = {(r["campaign"], r["run"]) for r in jl(dst)}
    if dst.exists():
        good = [x for x in dst.read_text().splitlines() if x.strip() and '"error"' not in x[:300]]
        dst.write_text("".join(x + "\n" for x in good))
    todo = [i for i in its if (i["campaign"], i["run"]) not in done]
    print(f"{time.strftime('%T')} {dst.name}: {len(todo)} to do ({len(its) - len(todo)} done)", flush=True)
    if not todo:
        return
    with Pool(jobs, initializer=_init, initargs=(kind,), maxtasksperchild=20) as p, dst.open("a") as fh:
        for k, r in enumerate(p.imap_unordered(fn, todo), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0 or k == len(todo):
                print(f"{time.strftime('%T')}   {k}/{len(todo)} {r['run']} {r.get('error', '')} {r.get('tb', '')[-500:]}", flush=True)


# ------------------------------------------------------------------------------------------- Part 2 layer 1
def _spans(it):
    import det_eval as d
    import f6pass as F
    import k5_contrib as K
    import r2
    import cfgscore as C
    import shadow_v2_step3 as s3
    import shadow_v2_step5 as s5
    import shadow_v3 as V
    from runpath import resolve
    rd = resolve(str(Q / it["rel"]))
    before = K.folder_state(rd)
    F.B.b3.TMP_ROOT = OUT / "rnew" / "ticks"
    F.B.b3.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=rd.name + "-", dir=F.B.b3.TMP_ROOT))
    t0 = time.time()
    try:
        F.B.b3.patch_ticks(tmp)
        C.use_fresh_ticks(tmp)          # fresh tick files (counted packets), as rescore._spans
        r2._setup()
        run = d.Run(rd)
        fl, _how = F.tick_frames(run, tmp)
        sp = F.spans_of(run, fl)
        sp.pop("const", None)
        V.setup()
        fin = lambda x: round(float(run.duration if x == float("inf") else x), 4)  # noqa: E731
        for n in LEVELS:
            if n == 6:
                continue
            sp[f"L{n}"] = {s: [(fin(a), fin(b), fin(o)) for a, b, o in s5.on_spans(s3.run_cusum(df, V.LABEL, 12.0 * n, False), s3.THETA_ON)]
                           for s, df in fl.items()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if K.folder_state(rd) != before:
        raise RuntimeError("run folder changed")
    return {"run": it["run"], "campaign": it["campaign"], "spans": json.loads(json.dumps(sp)), "cpu_s": round(time.time() - t0, 1)}


def spans_w(it):
    try:
        return _spans(it)
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "campaign": it["campaign"], "error": repr(ex), "tb": traceback.format_exc()[-1500:]}


def _init_spans(_kind):
    import d4score
    d4score.SCR = OUT / "d4"


# ------------------------------------------------------------------------------------------- report helpers
def meta():
    return {(r["campaign"], r["run"]): r for r in plist()}


def groups(M):
    G = [("all", lambda k: True), ("without slow rise", lambda k: not slow(k[1]))]
    for q in ("drop-tail", "CoDel", "PIE", "FQ-CoDel", "RED", "mixab"):
        G.append((f"queue {q}", (lambda q: lambda k: M[k]["queue"] == q)(q)))
    for c in ("BBR", "Copa"):
        G.append((f"controller {c}", (lambda c: lambda k: M[k]["cc"] == c)(c)))
    return G


def by_cfg(rows, M, det, flt, ev_only):
    """{cfg: list of flow tallies} for runs passing flt"""
    C = defaultdict(list)
    for r in rows:
        k = (r["campaign"], r["run"])
        if k not in M or not flt(k) or (ev_only and r["fa_only"]):
            continue
        for fo in r["flows"].values():
            d = fo["det"].get(det)
            if d is not None:
                C[cfg_of(r["run"])].append((fo, d))
    return C


def A(vals):
    v = [x for x in vals if x is not None and np.isfinite(x)]
    return (float(np.mean(v)), len(v)) if v else (None, 0)


def measures(rows, M, det, flt):
    E = by_cfg(rows, M, det, flt, True)
    F = by_cfg(rows, M, det, flt, False)
    o = {}

    def s(lst, path):
        t = 0.0
        for fo, d in lst:
            x = d
            for p in path:
                x = x.get(p, 0) if isinstance(x, dict) else 0
            t += x
        return t
    ratio = lambda num, den: A([s(L, num) / s(L, den) if s(L, den) else None for L in E.values()])  # noqa: E731
    o["P_C"] = A([s(L, ("main", "in")) / (s(L, ("main", "in")) + s(L, ("main", "fpC"))) if s(L, ("main", "n")) and s(L, ("main", "ep"))
                  and s(L, ("main", "in")) + s(L, ("main", "fpC")) else None for L in E.values()])
    o["P_O"] = A([s(L, ("main", "in")) / (s(L, ("main", "in")) + s(L, ("main", "fpO"))) if s(L, ("main", "n")) and s(L, ("main", "ep"))
                  and s(L, ("main", "in")) + s(L, ("main", "fpO")) else None for L in E.values()])
    o["P_GQ"] = A([sum(d["gq"][1] for _f, d in L) / (sum(d["gq"][1] + d["gq"][2] for _f, d in L))
                   if sum(d["gq"][1] + d["gq"][2] for _f, d in L) else None for L in E.values()])
    o["P_G1"] = A([sum(d["g1r"] for _f, d in L) / s(L, ("main", "n")) if s(L, ("main", "n")) else None for L in E.values()])
    o["newR"] = ratio(("main", "det"), ("main", "ep"))
    o["AON"] = ratio(("main", "aon"), ("main", "ep"))
    o["FA_C"] = A([3600 * s(L, ("main", "fpC")) / sum(fo["clear_s"] for fo, _d in L) if sum(fo["clear_s"] for fo, _d in L) else None for L in F.values()])
    o["FA_O"] = A([3600 * s(L, ("main", "fpO")) / sum(fo["out_s"] for fo, _d in L) if sum(fo["out_s"] for fo, _d in L) else None for L in F.values()])
    o["dist"] = W.dist({c: [v for _f, d in L for v in d["ton"]] for c, L in E.items()}, (0.0, 0.1, 0.2, 0.3, 0.4, 0.6, 1.0, 2.0))
    o["dist_new"] = None
    for B in BUDGETS:
        hn = {c: s(L, ("h", B, "hn")) for c, L in E.items()}
        o[f"H{B}"] = A([hn[c] / s(L, ("main", "ep")) if s(L, ("main", "ep")) else None for c, L in E.items()])
        for k in ("hon", "l05b", "l1b", "on0", "l05", "l1"):
            o[f"H{B}_{k}"] = A([s(L, ("h", B, k)) / hn[c] if hn[c] else None for c, L in E.items()])
        n0 = sum(s(L, ("h", B, "on0")) for L in E.values())
        o[f"H{B}_still"] = (sum(s(L, ("h", B, "on0_at_harm")) for L in E.values()) / n0) if n0 else None
    ep = {c: s(L, ("main", "ep")) for c, L in E.items()}
    for k in ("on", "after", "none"):
        o[f"miss_{k}"] = A([s(L, ("miss", k)) / ep[c] if ep[c] else None for c, L in E.items()])
    o["oldR"] = ratio(("old", "det"), ("old", "ep"))
    o["old_P_C"] = A([s(L, ("old", "in")) / (s(L, ("old", "in")) + s(L, ("old", "fpC"))) if s(L, ("old", "in")) + s(L, ("old", "fpC")) else None
                      for L in E.values()])
    lat = {c: [v for _f, d in L for v in d["old"]["lat"]] for c, L in E.items()}
    o["old_D50"] = A([float(np.percentile(v, 50)) if v else None for v in lat.values()])
    o["old_D90"] = A([float(np.percentile(v, 90)) if v else None for v in lat.values()])
    o["cfg_ev"], o["cfg_fa"] = len(E), len(F)
    o["fa_cfgs"] = frozenset(c for c, L in F.items() if sum(fo["clear_s"] for fo, _d in L) or sum(fo["out_s"] for fo, _d in L))
    return o


def fa(x):
    """FA value with the number of configurations under its mean"""
    return "-" if x[0] is None else f"{x[0]:.2f} ({x[1]})"


def fa_check(R, G, rows, M):
    """FA configuration sets: ours = GCC overuse = RFC 8382 test; BBR bandwidth drop = ours without Copa"""
    L = ["### FA coverage check", "",
         "Every FA value above carries its configuration count. Ours, GCC overuse and the RFC 8382 test must cover the same "
         "configurations; BBR bandwidth drop the same without the Copa configurations (no BBR bandwidth estimate on Copa). "
         "The last two columns give ours over exactly the BBR bandwidth drop configurations.", "",
         "| group | ours | GCC overuse | RFC 8382 test | BBR bandwidth drop | ours = GCC = RFC | BBR bw = ours without Copa | ours FA C on BBR bw set | ours FA O on BBR bw set |",
         "|" + "---|" * 9]
    bad = 0
    for g, flt in G:
        o, gc, rf, bw = (R[(d, g)]["fa_cfgs"] for d in ("f6:n6", "D2-gcc", "D4-rfc8382", "D1-bw"))
        copa = {cfg_of(k[1]) for k in M if M[k]["cc"] == "Copa"}
        e1, e2 = o == gc == rf, bw == o - copa
        bad += (not e1) + (not e2)
        sub = measures(rows, M, "f6:n6", lambda k, f=flt, b=bw: f(k) and cfg_of(k[1]) in b) if bw else None
        L.append(f"| {g} | {len(o)} | {len(gc)} | {len(rf)} | {len(bw)} | {'yes' if e1 else 'NO'} | {'yes' if e2 else 'NO'} | "
                 f"{fa(sub['FA_C']) if sub else '-'} | {fa(sub['FA_O']) if sub else '-'} |")
    L += ["", f"FA coverage: {'all groups match' if not bad else f'{bad} MISMATCHES - do not use the FA columns'}.", ""]
    return L


def f3(x, d=3):
    if isinstance(x, tuple):
        x = x[0]
    return "-" if x is None else f"{x:.{d}f}"


def ms(x):
    return "not reached" if x is None else f"{1000 * x:.0f}"


def n_of(x):
    return x[1] if isinstance(x, tuple) else "-"


def checks(rows, kind):
    """main-rule tallies against Main's layer 2 (score-0.5-end.jsonl, calm-0.5-end.jsonl), our detector"""
    if kind != "new":
        P = {(r["campaign"], r["run"]): r["spans"]["n6"] for r in jl(OUT / "rescore" / "spans.jsonl")}
        Sp = {(r["campaign"], r["run"]): r["spans"].get("n6") for r in jl(OUT / "rnew" / "parts-spans.jsonl")}
        same = sum(1 for k, v in Sp.items() if k in P and v == P[k])
        return [f"Part 2 n6 spans equal to rescore/spans.jsonl n6: {same} of {sum(1 for k in Sp if k in P)} runs."]
    ref = {(r["campaign"], r["run"]): r for r in jl(OUT / "rescore" / "score-0.5-end.jsonl")}
    cal = {(r["campaign"], r["run"]): r for r in jl(OUT / "rescore" / "calm-0.5-end.jsonl")}
    n = bad = nc = badc = 0
    ex = []
    for r in rows:
        k = (r["campaign"], r["run"])
        for s, fo in r["flows"].items():
            d = fo["det"].get("f6:n6")
            if d is None:
                continue
            q = (ref.get(k, {}).get("flows", {}).get(s, {}).get("det", {})).get("f6:n6")
            if q is not None:
                n += 1
                mine = (d["main"]["ep"], d["main"]["det"], d["main"]["aon"], d["main"]["in"], d["main"]["fpC"], d["main"]["fpO"], d.get("g1r"))
                pub = (q["ep"], q["det"], q["aon"], q["in"], q["fp"], q["fp_all"], q.get("g1r") if d.get("g1r") is not None else None)
                if mine != pub:
                    bad += 1
                    if len(ex) < 4:
                        ex.append((r["run"], s, mine, pub))
            c = cal.get(k, {}).get("flows", {}).get(s)
            if c is not None:
                nc += 1
                badc += [d["main"]["n"], d["main"]["fpC"], d["main"]["fpO"]] != c["n6"]
    return [f"Check against Main's layer 2 (PRE 0.5, window to the end), our detector: {n} event flow rows, {bad} differ"
            + (f" {ex}" if ex else "") + f"; {nc} false-alarm-only flow rows (calm-0.5-end), {badc} differ."]


# ------------------------------------------------------------------------------------------- Part 1 report
def report():
    M = meta()
    rows = [r for r in jl(OUT / "rnew" / "flows.jsonl") if (r["campaign"], r["run"]) in M]
    err = [r["run"] for r in map(json.loads, open(OUT / "rnew" / "flows.jsonl")) if "error" in r]
    G = groups(M)
    nev = sum(1 for r in rows if not r["fa_only"])
    L = ["# Detection measures, re-frozen detector (2026-12-01), confirmed scoring rule", "",
         f"List: {LIST.name}, D == True: {len(rows)} of {len(M)} runs scored ({nev} with a stimulus, {len(rows) - nev} false-alarm only); "
         f"errors: {', '.join(err) or 'none'}. Way A: configuration = R/cfg.py cfg_of, its repetitions and video flows summed, then the "
         "mean over configurations. 'cfg' = configurations under the mean (event measures: configurations with a stimulus; FA: all). "
         "Definitions: R/rnew.py docstring. All values measured [M].", ""]
    L += checks(rows, "new") + [""]
    R = {}
    for det, name in DETS:
        for g, flt in G:
            R[(det, g)] = measures(rows, M, det, flt)
    # a
    L += ["## a. Detection table (main rule: [a - 0.5 s, b]; GT-H 0.6 s)", "",
          "| detector | group | cfg event / FA | P rule C | P rule O | P vs GT-Q | P vs GT1 | new alarm | alarm on | on <= 400 ms | on <= 600 ms | "
          "on <= 1000 ms | time to ON p50 / p90 ms | FA C (cfg) | FA O (cfg) | on at harm | lead (b) >= 0.5 s | lead (b) >= 1 s | already on | still on at harm |",
          "|" + "---|" * 20]
    for det, name in DETS:
        for g, _f in G:
            o = R[(det, g)]
            if not o["cfg_ev"] and not o["cfg_fa"]:
                continue
            dd = o["dist"] or {"at": {}, "Q50": None, "Q90": None}
            at = lambda x: f3(dd["at"].get(x)) if dd["at"] else "-"  # noqa: E731
            L.append(f"| {name} | {g} | {o['cfg_ev']} / {o['cfg_fa']} | {f3(o['P_C'])} | {f3(o['P_O'])} | {f3(o['P_GQ'])} | {f3(o['P_G1'])} | "
                     f"{f3(o['newR'])} | {f3(o['AON'])} | {at(0.4)} | {at(0.6)} | {at(1.0)} | {ms(dd['Q50'])} / {ms(dd['Q90'])} | "
                     f"{fa(o['FA_C'])} | {fa(o['FA_O'])} | {f3(o['H0.6_hon'])} | {f3(o['H0.6_l05b'])} | {f3(o['H0.6_l1b'])} | "
                     f"{f3(o['H0.6_on0'])} | {f3(o['H0.6_still'])} |")
    L += ["", "FA C / FA O: value (configurations under the mean).", ""] + fa_check(R, G, rows, M)
    L += ["", "Configurations under a mean, where they differ from 'cfg event': P rule C / P vs GT-Q / on at harm cover only configurations "
          "with a start, a GT-Q episode, a harmful period. Per cell counts: P rule C, P vs GT-Q, on at harm:", "",
          "| detector | group | P rule C | P vs GT-Q | P vs GT1 | on at harm |", "|---|---|---|---|---|---|"]
    for det, name in DETS:
        for g, _f in G:
            o = R[(det, g)]
            if o["cfg_ev"]:
                L.append(f"| {name} | {g} | {n_of(o['P_C'])} | {n_of(o['P_GQ'])} | {n_of(o['P_G1'])} | {n_of(o['H0.6_hon'])} |")
    # b
    XS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.6, 1.0, 2.0)
    L += ["", "## b. Time to ON, complete distribution (every period; never = not detected)", "",
          "| detector | group | cfg | " + " | ".join(f"<= {int(1000 * x)} ms" for x in XS) + " | within the period | p50 ms | p90 ms |",
          "|" + "---|" * (len(XS) + 6)]
    for det, name in DETS:
        for g, _f in G:
            dd = R[(det, g)]["dist"]
            if dd:
                L.append(f"| {name} | {g} | {dd['cfg']} | " + " | ".join(f"{dd['at'][x]:.3f}" for x in XS) + f" | {dd['ep']:.3f} | {ms(dd['Q50'])} | {ms(dd['Q90'])} |")
    # c
    L += ["", "## c. Our detector: periods without a new alarm (share of all periods)", "",
          "| group | cfg | no new alarm | already on | after the period | none |", "|---|---|---|---|---|---|"]
    for g, _f in G:
        o = R[("f6:n6", g)]
        if o["cfg_ev"]:
            parts = [o[f"miss_{k}"][0] if o[f"miss_{k}"][0] is not None else 0.0 for k in ("on", "after", "none")]
            L.append(f"| {g} | {o['cfg_ev']} | {sum(parts):.3f} | {parts[0]:.3f} | {parts[1]:.3f} | {parts[2]:.3f} |")
    # d
    L += ["", "## d. GT-H at 0.4 / 0.6 / 1.0 s (PRE 0.5 s)", "",
          "| detector | group | budget s | cfg (with harm) | harmful | on at harm | lead (b) >= 0.5 s | lead (b) >= 1 s | already on | still on at harm "
          "| lead >= 0.5 s (new start only) | lead >= 1 s (new start only) |", "|" + "---|" * 12]
    for det, name in DETS:
        for g, _f in G:
            o = R[(det, g)]
            if not o["cfg_ev"]:
                continue
            for B in BUDGETS:
                L.append(f"| {name} | {g} | {B} | {o['cfg_ev']} ({n_of(o[f'H{B}_hon'])}) | {f3(o[f'H{B}'])} | {f3(o[f'H{B}_hon'])} | {f3(o[f'H{B}_l05b'])} | "
                         f"{f3(o[f'H{B}_l1b'])} | {f3(o[f'H{B}_on0'])} | {f3(o[f'H{B}_still'])} | {f3(o[f'H{B}_l05'])} | {f3(o[f'H{B}_l1'])} |")
    # old rule
    L += ["", "## Old rule, for comparison only ([a - 1 s, min(b, a + 2 s)])", "",
          "| detector | group | cfg | P rule C (old) | onset R (old) | delay p50 / p90 ms, detected (old) |", "|---|---|---|---|---|---|"]
    for det, name in DETS:
        for g in ("all", "without slow rise"):
            o = R[(det, g)]
            L.append(f"| {name} | {g} | {o['cfg_ev']} | {f3(o['old_P_C'])} | {f3(o['oldR'])} | "
                     f"{ms(o['old_D50'][0])} / {ms(o['old_D90'][0])} |")
    L.append("")
    (HERE / "scoring-new-detector.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:12]))
    plot_on(R)


def plot_on(R):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rfig
    rfig.setup()
    fig, axs = plt.subplots(1, 2, figsize=(2 * rfig.W, rfig.H), sharey=True)
    for ax, g, title in ((axs[0], "all", "All configurations"), (axs[1], "without slow rise", "Without slow rise")):
        for det, _n in DETS:
            dd = R[(det, g)]["dist"]
            if not dd or not len(dd["cdf"][0]):
                continue
            gx, cy = dd["cdf"]
            ax.step(np.concatenate(([0.0], gx)), np.concatenate(([0.0], cy)), where="post", label=rfig.NAMES[det], **rfig.STYLE[det])
        for b in (0.4, 0.6, 1.0):
            ax.axvline(b, color="0.7", lw=0.5, ls=(0, (2, 2)))
        ax.set_xlim(0, 3.0)
        ax.set_ylim(0, 1.0)
        ax.set_xlabel("Time to alarm on after the period start (s)")
        ax.text(0.02, 0.97, title, transform=ax.transAxes, va="top", fontsize=7.5)
        ax.grid(True, color="0.85", lw=0.4)
    axs[0].set_ylabel("Share of all periods\n(configurations weighted equally)")
    axs[1].legend(loc="lower right", frameon=False)
    fig.tight_layout(pad=0.3)
    (HERE / "fig").mkdir(exist_ok=True)
    fig.savefig(HERE / "fig" / "time-to-on-new.pdf")
    fig.savefig(HERE / "fig" / "time-to-on-new.png", dpi=200)
    print("wrote", HERE / "fig" / "time-to-on-new.pdf")


# ------------------------------------------------------------------------------------------- Part 2 report
def preport():
    M = meta()
    rows = [r for r in jl(OUT / "rnew" / "parts-flows.jsonl") if (r["campaign"], r["run"]) in M]
    base = [r for r in jl(OUT / "rnew" / "flows.jsonl") if (r["campaign"], r["run"]) in M]
    G = [("all", lambda k: True), ("without slow rise", lambda k: not slow(k[1]))]
    L = ["# Parts table and level curve, re-frozen detector (2026-12-01), confirmed scoring rule", "",
         f"List: {LIST.name}, D == True: {len(rows)} of {len(M)} runs scored. Way A as in R/scoring-new-detector.md. Measured [M].", ""]
    L += checks(rows, "parts") + [""]
    hdr = ("| detector | group | cfg event / FA | P rule C | P rule O | new alarm | alarm on | on <= 400 ms | on <= 600 ms | on <= 1000 ms | "
           "time to ON p50 / p90 ms | FA C (cfg) | FA O (cfg) | on at harm | lead (b) >= 0.5 s | lead (b) >= 1 s |")

    def line(name, g, o):
        dd = o["dist"] or {"at": {}, "Q50": None, "Q90": None}
        at = lambda x: f3(dd["at"].get(x)) if dd["at"] else "-"  # noqa: E731
        return (f"| {name} | {g} | {o['cfg_ev']} / {o['cfg_fa']} | {f3(o['P_C'])} | {f3(o['P_O'])} | {f3(o['newR'])} | {f3(o['AON'])} | {at(0.4)} | "
                f"{at(0.6)} | {at(1.0)} | {ms(dd['Q50'])} / {ms(dd['Q90'])} | {fa(o['FA_C'])} | {fa(o['FA_O'])} | {f3(o['H0.6_hon'])} | "
                f"{f3(o['H0.6_l05b'])} | {f3(o['H0.6_l1b'])} |")
    L += ["## Parts table", "", hdr, "|" + "---|" * 16]
    for det, name in PARTS:
        for g, flt in G:
            L.append(line(name, g, measures(rows, M, det, flt)))
    L += ["", "## Level curve (G = 12 n; n = 6 is the detector)", "", hdr.replace("| detector |", "| n |"), "|" + "---|" * 16]
    curve = {}
    for n in LEVELS:
        det = "n6" if n == 6 else f"L{n}"
        for g, flt in G:
            o = measures(rows, M, det, flt)
            curve[(n, g)] = o
            L.append(line(str(n), g, o))
    basept = {d: measures(base, M, d, G[0][1]) for d, _n in DETS}
    nos = measures(rows, M, "n6", G[1][1])
    L += ["", "Alarm events of every level and part: DIR/rnew/parts-spans.jsonl, one line per run "
          "{run, campaign, spans: {n6, noF2, noloss, noF1, nomask, cap2h, cap8h, L3, L4, L5, L7, L8, L10, L12: {flow: [[t_alarm, t_end, t_onset]]}}}.", ""]
    (HERE / "parts-new-detector.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:8]))
    with open(OUT / "rnew" / "level-curve.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["n", "group", "cfg_ev", "cfg_fa", "time_to_on_p50_s", "time_to_on_p90_s", "on_le_600", "FA_C", "FA_C_cfg", "FA_O", "FA_O_cfg", "P_C", "newR"])
        for (n, g), o in curve.items():
            dd = o["dist"] or {}
            w.writerow([n, g, o["cfg_ev"], o["cfg_fa"], dd.get("Q50"), dd.get("Q90"), (dd.get("at") or {}).get(0.6), o["FA_C"][0], o["FA_C"][1], o["FA_O"][0], o["FA_O"][1], o["P_C"][0], o["newR"][0]])
    plot_level(curve, basept, nos)


def plot_level(curve, basept, nos):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import rfig
    rfig.setup()
    fig, ax = plt.subplots(figsize=(rfig.W, rfig.H))
    pts = [(n, curve[(n, "all")]) for n in LEVELS if curve[(n, "all")]["dist"] and curve[(n, "all")]["dist"]["Q50"] is not None]
    x = [o["FA_C"][0] for _n, o in pts]
    y = [1000 * o["dist"]["Q50"] for _n, o in pts]
    ax.plot(x, y, marker="o", color="0.0", lw=1.2, ms=3, label="Our detector, n = 3 … 12")
    for (n, _o), xi, yi in zip(pts, x, y):
        if n in (3, 6, 12):
            ax.annotate(f"n = {n}", (xi, yi), textcoords="offset points", xytext=(-30, 4) if n == 3 else (4, 3), fontsize=6.5)
    if nos["dist"] and nos["dist"]["Q50"] is not None:
        ax.plot([nos["FA_C"][0]], [1000 * nos["dist"]["Q50"]], marker="o", ls="none", color="#000000", mfc="white", mew=1.0, ms=5,
                label="Our detector, n = 6, without slow rise")
    for d, mk in rfig.MARK.items():
        o = basept[d]
        if o["dist"] and o["dist"]["Q50"] is not None and o["FA_C"][0]:
            ax.plot([o["FA_C"][0]], [1000 * o["dist"]["Q50"]], marker=mk, ls="none", color=rfig.STYLE[d]["color"], mfc="white", mew=1.0,
                    label=rfig.NAMES[d])
    ax.set_xscale("log")
    ax.set_xlabel("False alarms per flow-hour (rule C)")
    ax.set_ylabel("Time to alarm on, p50 (ms)")
    ax.grid(True, which="both", color="0.88", lw=0.4)
    ax.legend(loc="upper right", frameon=False)
    fig.tight_layout(pad=0.3)
    fig.savefig(HERE / "fig" / "level-curve-new.pdf")
    fig.savefig(HERE / "fig" / "level-curve-new.png", dpi=200)
    print("wrote", HERE / "fig" / "level-curve-new.pdf")


if __name__ == "__main__":
    a = sys.argv[1:]
    OUT = Path(a[a.index("--out") + 1]).resolve()
    W.OUT = OUT
    assert not str(OUT).startswith(("/tmp", str(Q.resolve()))), "output must be outside /tmp and quiclab"
    if "--list" in a:
        LIST = Path(a[a.index("--list") + 1]).resolve()
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    only = int(a[a.index("--only") + 1]) if "--only" in a else 0
    (OUT / "rnew").mkdir(parents=True, exist_ok=True)
    tag = "-test" if only else ""
    if a[0] == "score":
        need = {(r["campaign"], r["run"]) for r in jl(OUT / "rescore" / "spans.jsonl")}
        drop_stale(OUT / "rnew" / f"flows{tag}.jsonl")
        pool(run_w, items(only, need), jobs, OUT / "rnew" / f"flows{tag}.jsonl", "new")
    elif a[0] == "calmbase":
        calmbase(jobs)
    elif a[0] == "spans":
        need = {(r["campaign"], r["run"]) for r in plist()}
        its = items(only, need)
        dst = OUT / "rnew" / f"parts-spans{tag}.jsonl"
        done = {(r["campaign"], r["run"]) for r in jl(dst)}
        todo = [i for i in its if (i["campaign"], i["run"]) not in done]
        print(f"{time.strftime('%T')} {dst.name}: {len(todo)} to do", flush=True)
        with Pool(jobs, initializer=_init_spans, initargs=("",), maxtasksperchild=2) as p, dst.open("a") as fh:
            for k, r in enumerate(p.imap_unordered(spans_w, todo), 1):
                fh.write(json.dumps(r) + "\n")
                fh.flush()
                if "error" in r or k % 25 == 0 or k == len(todo):
                    print(f"{time.strftime('%T')}   {k}/{len(todo)} {r['run']} {r.get('cpu_s', '')} {r.get('error', '')} {r.get('tb', '')[-500:]}", flush=True)
    elif a[0] == "pscore":
        need = {(r["campaign"], r["run"]) for r in jl(OUT / "rnew" / "parts-spans.jsonl")}
        pool(run_w, items(only, need), jobs, OUT / "rnew" / f"parts-flows{tag}.jsonl", "parts")
    elif a[0] == "report":
        report()
    elif a[0] == "preport":
        preport()
