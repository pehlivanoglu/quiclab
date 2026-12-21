#!/usr/bin/env python3
"""The paper's detector scoring (user, FREEZE-6 item 2): one entry point. Read only on run folders.

    paper_score.py rows [--jobs N] [--only K]   -> scratchpad f6/rows.jsonl (per run, per flow, per detector)

Truths and measures (the definitions of D4 version 3, code in D4/gtl_fix.py and D4/d4score3.py, reused unchanged):
  GT-L     GT3 source B with need_path, corrected: chains of one client's episodes with one onset merged (gtl_fix)
  P rule C one-unit precision: starts in [a - 1 s, b] of a GT-L episode / (those + CLEAR false starts)
  P rule O one-unit precision with every start outside [a - 1 s, b] of all episodes counted false
  FA       rule C per CLEAR flow-hour; rule O per flow-hour outside GT-L episodes (after the warm-up)
  recall   onset recall (first start in [a - 1 s, min(b, a + 2 s)]), alarm-on recall; need_path on and off
  delay    p50 / p90 from the GT-L onset; from the GT1 start on the path (same window)
  GT1 P    start in [s - T_f, e + R_h + T_f] of a GT1 episode on a hop of the path (T_f frame interval, R_h largest
           base RTT through the hop)
  GT-H 600 on GT-L episodes (a frame generated in [a, b] misses 600 ms; t_harm = its deadline): on at harm, lead;
           the GT-Q unit next to it
  shifted random alarms (100 shifts) for the main detector
Added here (FLAG, defined here): overhang = for every GT-L episode (a >= warm-up) whose end b lies inside an alarm
  span, span end - b (seconds); 'overhang' lists them per flow and detector.
Runs: the 546 step-B rows, the 66 K6 rows, the B4 microbenchmark rows (each without CAKE and the S2/A1 removed runs).
Spans: F6/rows.jsonl (shadow_v3_n6 and its variants, prefixed 'f6:') and the detector pass (baselines D1-bw, D2-gcc,
D4-rfc8382; the 546 runs only).
Supersedes as the scoring of the paper: scoring-audit-2026-11-19/stepb_report.py tables (GT-L uncorrected, two-unit
precision, GT-H on GT-Q episodes), B-detector-v3.md, T1b-ground-truth-holes.md Q7 / Q3 rules, D4 tables-det.md and
the D4 v3 tables (G 67.7 / frame interval).
"""
from __future__ import annotations

import csv
import json
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "D4")]
import d4score as D  # noqa: E402
import d4score3 as X  # noqa: E402

SCR = D.SCR.parent / "f6"
MAIN = "f6:n6"
DETS = tuple(f"f6:{d}" for d in ("n6", "noF2", "noF1", "noloss", "const", "nomask", "cap2h", "cap8h")) + ("D1-bw", "D2-gcc", "D4-rfc8382")


def spans():
    """{(campaign, run): {detector: {flow: spans}}}. Keyed by campaign too: one run name exists in two campaigns
    (v4-C1-sjoin-copa-pfifo-r2 in 2026-11-16_0105_v4-K3 and 2026-11-19_2030_v4-rerun). Baselines (detector pass)
    exist for the 546 step-B runs only and are attached to those."""
    import b3
    import breport
    stepb = {}
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x[:x.index(', "duration"')] + "}")
            stepb[r["run"]] = r["campaign"]
    S = {}
    base = breport.spans_all()
    for run, camp in stepb.items():
        v = base.get(run, {})
        S[(camp, run)] = {k: v[k] for k in ("D1-bw", "D2-gcc", "D4-rfc8382") if k in v}
    for x in open(HERE / "rows.jsonl"):
        if x.strip() and '"error"' not in x[:300]:
            r = json.loads(x)
            S.setdefault((r["campaign"], r["run"]), {}).update({f"f6:{k}": v for k, v in r["spans"].items()})
    return S


def overhang(sp, eps, warm):
    out = []
    for a, b in eps:
        if a < warm:
            continue
        for x, y in sp:
            if x <= b <= y:
                out.append(round(y - b, 3))
                break
    return out


_flow_det = X.flow_det


def flow_det(f, fo_old, g, gt1, g1w, hl_new, hl_old, sp, dur, S, T1B):
    o = _flow_det(f, fo_old, g, gt1, g1w, hl_new, hl_old, sp, dur, S, T1B)
    o["overhang"] = overhang(sp, f["gtl"], S.WARM)
    return o


def init():
    X.flow_det = flow_det
    X.LEVELS = (MAIN,)                     # shifted random alarms for the main detector only
    X.BASES = tuple(d for d in DETS if d != MAIN)
    X.TICK = False
    global SPK
    SPK = spans()


SPK = None


def row_w(line):
    head = json.loads(line[:line.index(', "duration"')] + "}")
    X._S = {head["run"]: SPK.get((head["campaign"], head["run"]), {})}
    return X.row_w(line)


def lines():
    import b3
    rm = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    src = (b3.STEPB, P1 / "B" / "k6-stepb.jsonl", D.REP / "paper-v1-2026-11-26" / "B4" / "rows.jsonl")
    out = []
    for fsrc in src:
        for x in open(fsrc):
            if x.strip() and '"error"' not in x[:300]:
                name = x[9:x.index('"', 9)]
                if name not in rm and '"aqm": "cake"' not in x[:400]:
                    out.append(x)
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    SCR.mkdir(parents=True, exist_ok=True)
    ls = lines()
    out = SCR / "rows.jsonl"
    if "--only" in a:
        ls = ls[:int(a[a.index("--only") + 1])]
        out = SCR / "rows-test.jsonl"
    print(len(ls), "runs", flush=True)
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)
