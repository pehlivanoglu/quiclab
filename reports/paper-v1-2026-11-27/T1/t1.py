#!/usr/bin/env python3
"""T1 Part B (user note 2026-11-28): detector v3 and the baselines of B-detector-v3.md scored against GT-Q, GT-L and GT-H
side by side, and the alarms on which GT-Q and GT-L disagree. Read only (step-B rows + stored alarm spans).

    t1.py rows [--jobs N]   -> T1/rows.jsonl
    t1.py report            -> T1/t1-*.csv, T1/tables.md

Truth rows: reports/scoring-audit-2026-11-19/stepb/rows.jsonl (546 runs, the B-detector-v3.md list), prepared by
stepb_report.prep. Spans: B/rows*.jsonl ('v3-x1' = detector v3), detector pass (frozen, baselines) via breport.spans_all.
Current scorers unchanged: stepb_report.flow_score (GT-L) and gtq_score (GT-Q, GT-H 'on at harm', lead).
New here (same matching rules, other truth; FLAG, defined below, nothing tuned):
  GT-Q recall      = forward GT-Q episodes with a merged alarm start in the collar [t0 - W, t1 + d_obs + W] / all
                     (as views.py view C);  GT-Q alarm-on recall = an alarm span overlapping the collar.
  GT-Q FA / flow-h = merged starts outside every collar and gray interval / flow time (warm-up .. end - 1 s) outside
                     collars and gray; flows without a forward GT-Q episode: no W, not counted (as gtq_score), their
                     alarm starts are counted apart.
  GT-H precision   = merged starts in the collar of a HARMFUL (600 ms) episode / merged starts outside gray (views.py
                     view C, spec 6.5 strict);  GT-H FA / flow-h = the other non-gray merged starts / time outside
                     harmful collars and gray.
Disagreement (raw alarm starts after the warm-up, flows with a forward GT-Q episode): GT-Q class (in a collar / gray /
outside) x GT-L class (in the 2 s window of a GT-L episode = TP / inside a GT-L episode, outside its window = ignored /
CLEAR = FP / AMBIGUOUS or NO_DATA = ignored); for Q-yes / L-not-TP: is there a GT-L onset later in the same collar
(alarm before the client-side period; lead = that onset - alarm), or no GT-L episode overlapping the collar (a queue
the client does not feel); for L-TP / Q-no: gray, or no forward GT-Q episode within +-1 s (no queue at all).
"""
from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
REP = HERE.parents[1]
sys.path[:0] = [str(P1 / "B"), str(REP / "paper-v1-2026-11-26" / "B3"), str(REP / "scoring-audit-2026-11-19"), str(REP),
                str(REP.parent / "scripts")]
DETS = {"v3-x1": "detector v3", "frozen": "frozen detector", "D2-gcc": "GCC overuse detector",
        "D3-10ms-200ms": "fixed threshold 10 ms / 200 ms", "D4-rfc8382": "RFC 8382 bottleneck test", "D1-bw": "BBR bandwidth drop"}
ROWS = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/t1/rows.jsonl")  # intermediate
_S = None


def iv_len(iv, lo, hi):
    iv = sorted((max(lo, a), min(hi, b)) for a, b in iv if b > lo and a < hi)
    tot, cur = 0.0, None
    for a, b in iv:
        if cur is None or a > cur[1]:
            if cur:
                tot += cur[1] - cur[0]
            cur = [a, b]
        else:
            cur[1] = max(cur[1], b)
    if cur:
        tot += cur[1] - cur[0]
    return tot


def flow_extra(f, sp, dur):
    import stepb_report as S
    fwd = [e for e in f["gtq"] if e["dir"] == "forward"]
    out = defaultdict(float)
    st = sorted(a for a, b in sp if a >= S.WARM)
    if not fwd:
        out["noq_flow_starts"] = len(st)
        return out, []
    W = min(e["W"] for e in fwd)
    merged = []
    for x in st:
        if not merged or x - merged[-1] > W:
            merged.append(x)
    col = [(e["t0"] - e["W"], e["t1"] + (e["d_obs"] or 0.0) + e["W"], e) for e in fwd]
    hcol = [(lo, hi) for lo, hi, e in col if e["harm"]]
    gray = f["gray"]
    lo_t, hi_t = S.WARM, dur - S.SHUT
    out["q_ep"] = len(col)
    for lo, hi, e in col:
        out["q_det"] += any(lo <= x <= hi for x in merged)
        out["q_aon"] += any(a <= hi and b >= lo for a, b in sp)
    for x in merged:
        ing = any(a <= x <= b for a, b in gray)
        inq = any(lo <= x <= hi for lo, hi, _ in col)
        inh = any(lo <= x <= hi for lo, hi in hcol)
        if not ing or inq:
            out["h_den"] += 1
            out["h_tp"] += inh
        if not inq and not ing:
            out["q_fp"] += 1
        if not inh and not ing:
            out["h_fp"] += 1
    out["q_free_s"] = (hi_t - lo_t) - iv_len([(lo, hi) for lo, hi, _ in col] + list(gray), lo_t, hi_t)
    out["h_free_s"] = (hi_t - lo_t) - iv_len(hcol + list(gray), lo_t, hi_t)
    # disagreement on raw starts
    code, inep = f["_code"], f["_inep"]
    n = len(code)
    E = [(a, b) for a, b in f["gtl"] if a >= S.WARM]
    rec = []
    for x in st:
        qc = "Q:collar" if any(lo <= x <= hi for lo, hi, _ in col) else "Q:gray" if any(a <= x <= b for a, b in gray) else "Q:none"
        k = min(n - 1, int(x / S.GRID))
        if any(a - S.PRE <= x <= min(b, a + S.POST) for a, b in E):
            lc = "L:TP"
        elif inep[k]:
            lc = "L:in-episode"
        elif code[k] == S.CLEAR:
            lc = "L:CLEAR(FP)"
        else:
            lc = "L:ambiguous/no-data"
        sub, lead = "", None
        if qc == "Q:collar" and lc != "L:TP":
            cs = [(lo, hi) for lo, hi, _ in col if lo <= x <= hi]
            later = [a for a, b in E for lo, hi in cs if x < a <= hi]
            if later:
                sub, lead = "GT-L onset later in the same collar", min(later) - x
            elif not any(a <= hi and b >= lo for a, b in E for lo, hi in cs):
                sub = "no GT-L episode overlaps the collar (queue the client does not feel)"
            else:
                sub = "GT-L episode overlaps the collar, alarm outside its 2 s window"
        elif lc == "L:TP" and qc != "Q:collar":
            near = any(e["t0"] - 1.0 <= x <= e["t1"] + 1.0 for e in fwd)
            sub = "inside gray" if qc == "Q:gray" else ("forward GT-Q episode within 1 s (outside the collar)" if near
                                                        else "no forward GT-Q episode within 1 s (no queue at all)")
        rec.append((qc, lc, sub, lead))
    return out, rec


def _row(line):
    import stepb_report as S
    import dettab as T
    r = json.loads(line)
    sp_all = _S.get(r["run"]) or {}
    S.prep(r)
    res = {"run": r["run"], "aqm": r.get("aqm"), "cc": "copa" if "copa" in r["run"] else "bbr", "det": {}}
    for d in DETS:
        sp = sp_all.get(d)
        if sp is None:
            continue
        Ts, Qs, X, D = [], [], defaultdict(float), defaultdict(int)
        leads = []
        for s, f in r["flows"].items():
            fs = sp.get(s)
            if fs is None:
                continue
            fs = [tuple(v[:2]) for v in fs]
            Ts.append(dict(S.flow_score(f, r["duration"], {}, fs)))
            Qs.append(dict(S.gtq_score(f, {}, fs)))
            ex, rec = flow_extra(f, fs, r["duration"])
            for k, v in ex.items():
                X[k] += v
            for qc, lc, sub, lead in rec:
                D[f"{qc}|{lc}"] += 1
                if sub:
                    D[f"{qc}|{lc}|{sub}"] += 1
                if lead is not None:
                    leads.append(round(lead, 3))
        res["det"][d] = {"T": Ts, "Q": Qs, "X": dict(X), "D": dict(D), "leads": leads}
    return res


def init():
    global _S
    import breport
    _S = breport.spans_all()


def rows(jobs):
    import b3
    lines = []
    with open(b3.STEPB) as fh:
        lines = [x for x in fh if x.strip() and '"error"' not in x[:300]]
    with Pool(jobs, initializer=init) as p, ROWS.open("w") as out:
        for k, r in enumerate(p.imap_unordered(_row, lines, chunksize=4), 1):
            out.write(json.dumps(r, default=float) + "\n")
            if k % 50 == 0:
                print(k, flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "rows":
        rows(int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1)
