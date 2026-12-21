#!/usr/bin/env python3
"""NOTE F6-BW: BBR bandwidth-drop baseline (D1-bw) at other drop / look-back values. Nothing frozen changes.

    f6bw.py spans [--jobs N]   D1-bw spans of the 5 variants, main BBR runs      -> scratchpad f6/bw-spans.jsonl
    f6bw.py score [--jobs N]   paper scoring of those spans (no shifts)          -> scratchpad f6/bw-rows.jsonl
    f6bw.py report             columns of F6/tables.md section 1                 -> F6/bw-drop.md

Rule (reports/detector-r2-2026-11-16/r2.py, d1 + drop_rule, called unchanged with other arguments): on every ACK with
bbr_bw_bps > 0 in publishers/<pub>/<sid>-acks.csv, alarm while the estimate is below (1 - drop) x its highest value over
the trailing look-back. The detector pass (detpass-2026-11-21) used drop 0.10, look-back 5 s; the 'd10-l5' variant is
recomputed here and checked against those spans. Run list: main (paper_score.py lines(), step-B source), runs with
D1-bw spans in the detector pass (BBR) = 517. Scoring: d4score3._row with paper_score.flow_det (in-memory settings:
LEVELS empty, BASES = the variants); identical to the scoring of the D1-bw row in F6/tables.md section 1.
"""
from __future__ import annotations

import json
import math
import sys
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE), str(P1 / "D4"), str(P1.parent / "scoring-audit-2026-11-19"), str(P1.parent / "detector-r2-2026-11-16")]
import paper_score as PS  # noqa: E402
import f6report as R  # noqa: E402

VARS = [("bw:d05-l5", 0.05, 5.0), ("bw:d10-l5", 0.10, 5.0), ("bw:d20-l5", 0.20, 5.0), ("bw:d10-l2", 0.10, 2.0), ("bw:d10-l10", 0.10, 10.0)]
LAB = {"bw:d05-l5": "drop 5 %, look-back 5 s", "bw:d10-l5": "drop 10 %, look-back 5 s (as in section 1)",
       "bw:d20-l5": "drop 20 %, look-back 5 s", "bw:d10-l2": "drop 10 %, look-back 2 s", "bw:d10-l10": "drop 10 %, look-back 10 s"}
SP_OUT = PS.SCR / "bw-spans.jsonl"
ROW_OUT = PS.SCR / "bw-rows.jsonl"
MD = HERE / "bw-drop.md"


def main_lines():
    """Main-list step-B lines whose run has D1-bw spans in the detector pass."""
    import b3
    base = PS.spans()
    src = PS.lines()
    out = []
    for x in src:
        if not x.startswith('{"run"'):
            continue
        out.append((json.loads(x[:x.index(', "duration"')] + "}"), x))
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    keep = []
    for h, x in out:
        k = (h["campaign"], h["run"])
        if k in stepb and base.get(k, {}).get("D1-bw"):
            keep.append((h, x, base[k]["D1-bw"]))
    return keep


def _spans(it):
    import numpy as np
    import pandas as pd
    import det_eval as d
    import k5_contrib as K
    import r2
    from runpath import resolve
    h, ref = it
    try:
        rd = resolve(str(PS.D.Q / ".runs" / h["campaign"] / h["run"]))
        before = K.folder_state(rd)
        run = d.Run(rd)
        dur = run.duration
        fin = lambda v: round(float(dur if v == math.inf else v), 4)  # noqa: E731  (detpass.fin)
        sp = {n: {} for n, _, _ in VARS}
        for s in run.subs:
            a = pd.read_csv(run.sender_file(s, "acks"), usecols=["mono_us", "bbr_bw_bps"])
            a = a[a.bbr_bw_bps > 0]
            if not len(a):
                continue
            t = np.array([run.t_mono_us(x) for x in a.mono_us.values])
            x = a.bbr_bw_bps.values.astype(float)
            for n, fr, lk in VARS:
                sp[n][s] = [(fin(p), fin(q)) for p, q in r2.drop_rule(t, x, fr, lk)]
        if K.folder_state(rd) != before:
            raise RuntimeError("run folder changed")
        same = {s: [tuple(v[:2]) for v in ref.get(s, [])] == [tuple(v) for v in sp["bw:d10-l5"].get(s, [])] for s in set(ref) | set(sp["bw:d10-l5"])}
        return {"campaign": h["campaign"], "run": h["run"], "spans": sp, "ref_same": same}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"campaign": h["campaign"], "run": h["run"], "error": repr(ex), "tb": traceback.format_exc()[-1200:]}


def spans(jobs):
    items = [(h, ref) for h, _x, ref in main_lines()]
    print(len(items), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=40) as p, SP_OUT.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(_spans, items), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if "error" in r or k % 50 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)


SPK = None


def init():
    X = PS.X
    X.flow_det = PS.flow_det
    X.LEVELS = ()
    X.BASES = tuple(n for n, _, _ in VARS)
    X.TICK = False
    global SPK
    SPK = {}
    for x in open(SP_OUT):
        r = json.loads(x)
        if "error" not in r:
            SPK[(r["campaign"], r["run"])] = r["spans"]


def row_w(line):
    head = json.loads(line[:line.index(', "duration"')] + "}")
    PS.X._S = {head["run"]: SPK.get((head["campaign"], head["run"]), {})}
    return PS.X.row_w(line)


def score(jobs):
    have = set()
    for x in open(SP_OUT):
        r = json.loads(x)
        if "error" not in r:
            have.add((r["campaign"], r["run"]))
    ls = [x for h, x, _ in main_lines() if (h["campaign"], h["run"]) in have]
    print(len(ls), "runs", flush=True)
    with Pool(jobs, initializer=init, maxtasksperchild=40) as p, ROW_OUT.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(row_w, ls), 1):
            fh.write(json.dumps(r, default=float) + "\n")
            fh.flush()
            if "error" in r or k % 25 == 0:
                print(k, r["run"], r.get("error", ""), flush=True)


def report():
    sp = [json.loads(x) for x in open(SP_OUT)]
    sp_err = [r["run"] for r in sp if "error" in r]
    flows = [v for r in sp if "error" not in r for v in r["ref_same"].values()]
    rows = [json.loads(x) for x in open(ROW_OUT)]
    bad = [r["run"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    ref = [json.loads(x) for x in open(PS.SCR / "rows.jsonl")]
    keys = {(r["campaign"], r["run"]) for r in rows}
    ref = [r for r in ref if "error" not in r and (r["campaign"], r["run"]) in keys]
    L = ["# F6-BW. BBR bandwidth-drop baseline at other drop / look-back values", "",
         f"Run list: main, BBR runs with D1-bw spans = {len(keys)} runs (span errors {len(sp_err)}, scoring errors {len(bad)}). "
         "Rule: alarm while BBR's bandwidth estimate (every ACK with bbr_bw_bps > 0) is below (1 - drop) x its highest value over "
         "the trailing look-back (r2.py drop_rule, unchanged). Variants recomputed from the sender ACK logs; scoring as F6/tables.md "
         "section 1 (paper_score.py flow_det, no shifted copies, so that column is '-'). Columns as F6/tables.md section 1. "
         "No value proposed.", "",
         f"Check: the recomputed 10 % / 5 s spans equal the detector-pass D1-bw spans on {sum(flows)} of {len(flows)} flows. "
         "Reference row: D1-bw from F6/rows.jsonl (the section 1 row) on the same runs.", "",
         "| variant | flows | " + " | ".join(R.H) + " |", "|---|---|" + "---|" * len(R.H)]
    for name, rs, det in [("section 1 row (detector pass)", ref, "D1-bw")] + [(LAB[n], rows, n) for n, _, _ in VARS]:
        for fl, flt in (R.ALL, R.NOC):
            y = R.m(R.agg(rs, det, flt))
            L.append(f"| {name}{R.few(y['runs'])} | {fl} | " + " | ".join(R.cells(y)) + " |")
    L.append("")
    MD.write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    PS.SCR.mkdir(parents=True, exist_ok=True)
    {"spans": lambda: spans(jobs), "score": lambda: score(jobs), "report": report}[a[0]]()
