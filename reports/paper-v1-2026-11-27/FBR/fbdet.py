#!/usr/bin/env python3
"""FBR item 9: FlowBot's first stage scored as a detector, in the paper's form. Read only on run folders.

FlowBot's stage 1 (random forest, 'this flow is bottlenecked', per 1.5 s window; the same for every FlowBot model:
classifier random_forest_93_92.pkl on the window statistics) as alarm spans per client: consecutive flagged windows
joined, span [t, t + 1.5] (FB/fb_score.py's rule). Source: the test pass (WORK/testpass/fi02/<run>.json, 'stage1'),
else the earlier released-code pass (FB/out/<run>.v9.json, same stage 1: 40 of 40 runs identical).
Scoring: F6/paper_score.py unchanged (d4score3 rows: GT-L corrected, rule C / O precision, onset / alarm-on recall,
delay max(0, start - a), FA per CLEAR flow-hour, GT-H 600 on at harm), with the spans of detector 'FB-s1' only and no
shifted random alarms. Summary: R/rpool.py compute() (A = per configuration, counts summed over its runs; mean over
configurations), on the main list (step-B runs without the A1-removed and CAKE runs), video flows without sub-ctrl (NOC)
and with (ALL), next to detector v3 n = 6 on the same runs (F6 rows).

    fbdet.py rows [--jobs N] [--tag fbr]   -> ROOT/fbr/det-rows.jsonl (released stage 1, fi02 pass) or
                                              ROOT/fbr/det-rows-fbr.jsonl (the retrained stage 1, fbr pass only)
    fbdet.py report                        -> FBR/fbdet.md (both stage 1 rows when both row files exist)
"""
from __future__ import annotations

import csv
import json
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "F6"), str(P1 / "R")]
import paper_score as PS  # noqa: E402

X = PS.X
ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = ROOT / "fbr" / "det-rows.jsonl"
TP = Path("/home/ubuntu/Research/Repos/multirelay/fbr-work/testpass")
SRC = (TP / "fi02", ".json"), (P1 / "FB" / "out", ".v9.json")
SRCS = {None: SRC, "fbr": ((TP / "fbr", ".json"),)}   # fbr: retrained stage 1 (fbr-work/bin_cls/random_forest.pkl)
DET = "FB-s1"


def spans_for(run, tag=None):
    for d, suf in SRCS[tag]:
        f = d / f"{run}{suf}"
        if f.exists():
            cl = (d / f"{run}.clients").read_text().split()
            sp = {}
            for t, flags in json.loads(f.read_text())["stage1"]:
                for fl, b in flags:
                    s = sp.setdefault(cl[fl], [])
                    if b:
                        if s and abs(s[-1][1] - t) < 1e-6:
                            s[-1][1] = t + 1.5
                        else:
                            s.append([t, t + 1.5])
            return sp
    return None


def main_lines():
    import b3
    rm = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    out = []
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            name = x[9:x.index('"', 9)]
            if name not in rm and '"aqm": "cake"' not in x[:400]:
                out.append(x)
    return out


def init():
    X.flow_det = PS.flow_det
    X.LEVELS = ()
    X.BASES = (DET,)
    X.TICK = False


def row(line, tag=None):
    init()
    head = json.loads(line[:line.index(', "duration"')] + "}")
    X._S = {head["run"]: {DET: spans_for(head["run"], tag)}}
    return X.row_w(line)


def report():
    import rpool as RP
    R = RP.R
    fb = [r for r in R.jl(OUT) if "error" not in r]
    fo = OUT.with_name("det-rows-fbr.jsonl")
    fbr = [r for r in R.jl(fo) if "error" not in r] if fo.exists() else []
    keys = {(r["campaign"], r["run"]) for r in fb}
    n6 = [r for r in R.jl(ROOT / "f6" / "rows.jsonl") if "error" not in r and (r["campaign"], r["run"]) in keys]
    L = ["# FlowBot stage 1 as a detector (FBR item 9)", "",
         f"Main list runs with a stage-1 output: {len(fb)} of 539 ({len({R.cell(r['run']) for r in fb})} configurations). "
         "Cells: A = mean over configurations (counts of a configuration's runs summed) / median / p10-p90 "
         "(configurations entering). Definitions: FBR/fbdet.py, R/rpool.py.", ""]
    cols = [c for c in RP.COLS if c[0] in ("P_C", "R", "AON", "D50", "D90", "FA_C", "H_L")]
    for fl, flt in (("video flows without sub-ctrl", R.NOC[1]), ("all flows", R.ALL[1])):
        L += [f"## {fl}", "", "| detector | " + " | ".join(c[1] for c in cols) + " |", "|---" * (len(cols) + 1) + "|"]
        for lab, rs, det in (("FlowBot stage 1 (released classifier)", fb, DET),
                             *((("FlowBot stage 1 (retrained, fbr; " f"{len(fbr)} runs)", fbr, DET),) if fbr else ()),
                             ("detector v3, n = 6 (same runs)", n6, "f6:n6")):
            _P, A, _B, _d = RP.compute(rs, det, flt)
            L.append(f"| {lab} | " + " | ".join(RP.fs(k, RP.summ(v[k] for v in A.values())) for k, _l, _n in cols) + " |")
        L.append("")
    (HERE / "fbdet.md").write_text("\n".join(L))
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "rows":
        tag = a[a.index("--tag") + 1] if "--tag" in a else None
        ls = [x for x in main_lines() if spans_for(x[9:x.index('"', 9)], tag) is not None]
        if "--only" in a:
            ls = ls[:int(a[a.index("--only") + 1])]
        print(len(ls), "main-list runs with a stage-1 output", flush=True)
        out = OUT.with_name(f"det-rows{'-' + tag if tag else ''}{'-test' if '--only' in a else ''}.jsonl")
        out.parent.mkdir(parents=True, exist_ok=True)
        with ProcessPoolExecutor(jobs) as ex, out.open("w") as fh:
            for k, f in enumerate(as_completed([ex.submit(row, x, tag) for x in ls]), 1):
                r = f.result()
                fh.write(json.dumps(r, default=float) + "\n")
                fh.flush()
                if "error" in r or k % 25 == 0:
                    print(k, r["run"], r.get("error", ""), flush=True)
    elif a[0] == "report":
        report()
