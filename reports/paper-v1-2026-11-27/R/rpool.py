#!/usr/bin/env python3
"""TASK 'overall results with every configuration counted once': P (pooled), A (per configuration: summed counts),
B (per run, averaged per configuration). Reads DIR/f6/rows.jsonl (paper_score.py rows); nothing recomputed.

    rpool.py --out DIR     -> DIR/rpool.md, DIR/rpool-config.csv

Per unit (configuration under A, run under B) every ratio is the F6 formula (f6report / d4report3 m()) on the unit's
summed counts. Entry rules (from the task): a unit without a GT-L episode does not enter P rule C / O, GT1 P, onset R,
alarm-on R, delay, on at harm, lead; it enters FA rule C / O. A unit with no alarm start does not enter precision
(P rule C / O, GT1 P). Further drops, counted separately: delay needs a detected episode; on at harm / lead need a
harmful episode. Under B the configuration value is the mean over its runs that enter; the configuration enters when at
least one run does. Delay under A: p50 / p90 of the detected episodes of all repetitions together; under B: per-run p50 /
p90, averaged over the configuration's runs.
"""
from __future__ import annotations

import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "F6"), str(P1 / "D4"), str(P1.parent / "scoring-audit-2026-11-19")]
import f6report as R  # noqa: E402

DETS = [("f6:n6", "detector v3, n = 6 (frozen)"), ("D2-gcc", "GCC overuse detector"), ("D1-bw", "BBR bandwidth drop"),
        ("D4-rfc8382", "RFC 8382 bottleneck test")]
COLS = [("P_C", "P rule C", "prec"), ("P_O", "P rule O", "prec"), ("P_G1", "GT1 P", "prec"), ("R", "onset R", "ep"),
        ("AON", "alarm-on R", "ep"), ("D50", "delay p50 ms", "det"), ("D90", "delay p90 ms", "det"), ("FA_C", "FA rule C", "fa"),
        ("FA_O", "FA rule O", "fa"), ("H_L", "on at harm", "harm"), ("L05", "lead >= 0.5 s", "harm"), ("L1", "lead >= 1 s", "harm")]
SHORT = ["P_C", "R", "AON", "D50", "FA_C"]


def metrics(rs, det, flt):
    a = R.agg(rs, det, flt)
    if not a["runs"]:
        return None
    y = R.m(a)
    ep, n, det_n, hn = a["ep"], a["n"], len(a["lat"]), a["hl"][0]
    out = {"runs": a["runs"], "ep": int(ep), "starts": int(n)}
    for k, _l, need in COLS:
        v = {"L05": y["lead_L"][2], "L1": y["lead_L"][3]}.get(k, y.get(k))
        ok = {"prec": ep > 0 and n > 0, "ep": ep > 0, "det": ep > 0 and det_n > 0, "fa": True, "harm": ep > 0 and hn > 0}[need]
        out[k] = float(v) if ok and v is not None and np.isfinite(v) else None
    out["_why"] = {"noep": ep == 0, "nostart": n == 0, "nodet": det_n == 0, "noharm": hn == 0}
    return out


def summ(v):
    v = [x for x in v if x is not None]
    if not v:
        return None
    return {"mean": float(np.mean(v)), "p50": float(np.median(v)), "p10": float(np.percentile(v, 10)), "p90": float(np.percentile(v, 90)), "n": len(v)}


def fmt(k, x):
    if x is None:
        return "-"
    return f"{1000 * x:.0f}" if k in ("D50", "D90") else (f"{x:.2f}" if k.startswith("FA") else f"{x:.3f}")


def fs(k, s):
    return "-" if s is None else f"{fmt(k, s['mean'])} / {fmt(k, s['p50'])} / {fmt(k, s['p10'])}–{fmt(k, s['p90'])} ({s['n']})"


def compute(rs, det, flt):
    """{'P': metrics, 'A': {cfg: metrics}, 'B': {cfg: {col: mean, '_n': ...}}, 'drops': ...}"""
    byc = defaultdict(list)
    for r in rs:
        byc[R.cell(r["run"])].append(r)
    P = metrics(rs, det, flt)
    A, B, drops = {}, {}, {"A": Counter(), "B_runs": Counter(), "B_cfg": Counter()}
    for c, g in byc.items():
        ma = metrics(g, det, flt)
        if ma is None:
            continue
        A[c] = ma
        for k, _l, _n in COLS:
            if ma[k] is None:
                drops["A"][(k, "no GT-L episode" if ma["_why"]["noep"] else "other")] += 1
        per = [metrics([r], det, flt) for r in g]
        per = [x for x in per if x is not None]
        b = {"_runs": len(per)}
        for k, _l, _n in COLS:
            v = [x[k] for x in per if x[k] is not None]
            for x in per:
                if x[k] is None:
                    drops["B_runs"][(k, "no GT-L episode" if x["_why"]["noep"] else "no alarm start" if x["_why"]["nostart"] else "other")] += 1
            b[k] = float(np.mean(v)) if v else None
            if b[k] is None:
                drops["B_cfg"][k] += 1
        B[c] = b
    return P, A, B, drops


def main(out):
    import b3
    rows = [r for r in R.jl(out / "f6" / "rows.jsonl") if "error" not in r]
    stepb = set()
    for x in open(b3.STEPB):
        if x.strip() and '"error"' not in x[:300]:
            h = json.loads(x[:x.index(', "duration"')] + "}")
            stepb.add((h["campaign"], h["run"]))
    rm = {r["run"] for r in csv.DictReader(open(P1 / "S2" / "A1-removed-runs.csv"))}
    mainr = [r for r in rows if (r["campaign"], r["run"]) in stepb and r["run"] not in rm and r.get("aqm") != "cake"]
    K6 = [r for r in rows if r["campaign"] == R.K6]
    cfgs = sorted({R.cell(r["run"]) for r in mainr})
    L = ["# Overall results with every configuration counted once (P pooled / A per configuration / B per run)", "",
         f"Main list {len(mainr)} runs, {len(cfgs)} configurations (run name without -rN). Rows: {out}/f6/rows.jsonl (paper_score.py, "
         "rebuilt 2026-11-29, equal to F6/tables.md section 1). Summary cells: mean / median / p10–p90 (configurations entering). "
         "Definitions and entry rules: R/rpool.py docstring.", ""]
    # 2. repetitions
    rep = Counter(Counter(R.cell(r["run"]) for r in mainr).values())
    L += ["## Repetitions per configuration (main list)", "", "| runs per configuration | configurations | runs |", "|---|---|---|"]
    for k in sorted(rep):
        L.append(f"| {k} | {rep[k]} | {k * rep[k]} |")
    L += [f"| total | {sum(rep.values())} | {sum(k * v for k, v in rep.items())} |", ""]
    csvrows = []
    keep = {}
    for fl, flt in (R.ALL, R.NOC):
        L += [f"## 1. Main list, {fl}", "", "| detector | way | " + " | ".join(l for _k, l, _n in COLS) + " |", "|---|---|" + "---|" * len(COLS)]
        for det, name in DETS:
            P, A, B, drops = compute(mainr, det, flt)
            keep[(det, fl)] = (P, A, B, drops)
            L.append(f"| {name} | P ({P['runs']} runs) | " + " | ".join(fmt(k, P[k]) for k, _l, _n in COLS) + " |")
            L.append(f"| {name} | A ({len(A)} cfg) | " + " | ".join(fs(k, summ([a[k] for a in A.values()])) for k, _l, _n in COLS) + " |")
            L.append(f"| {name} | B ({len(B)} cfg) | " + " | ".join(fs(k, summ([b[k] for b in B.values()])) for k, _l, _n in COLS) + " |")
            for c in sorted(A):
                csvrows.append({"flows": fl, "detector": det, "configuration": c, "runs": A[c]["runs"], "episodes": A[c]["ep"], "starts": A[c]["starts"],
                                **{f"A_{k}": A[c][k] for k, _l, _n in COLS}, **{f"B_{k}": B[c][k] for k, _l, _n in COLS}})
        L += ["", "Drop-outs (configurations under A; runs and configurations under B), by column:", "",
              "| detector | column | A: no GT-L episode | A: other | B runs: no GT-L episode | B runs: no alarm start | B runs: other | B configurations out |",
              "|---|---|---|---|---|---|---|---|"]
        for det, name in DETS:
            d = keep[(det, fl)][3]
            for k, l, _n in COLS:
                vals = [d["A"][(k, "no GT-L episode")], d["A"][(k, "other")], d["B_runs"][(k, "no GT-L episode")], d["B_runs"][(k, "no alarm start")],
                        d["B_runs"][(k, "other")], d["B_cfg"][k]]
                if any(vals):
                    L.append(f"| {name} | {l} | " + " | ".join(str(v) for v in vals) + " |")
        L.append("")
    # 3-5 for our detector
    for fl, _flt in (R.ALL, R.NOC):
        P, A, B, _d = keep[("f6:n6", fl)]
        L += [f"## 3. Our detector under A, {fl}: extremes", ""]
        for title, k, rev in (("lowest P rule C", "P_C", False), ("lowest alarm-on R", "AON", False), ("highest delay p50", "D50", True),
                              ("highest FA rule C", "FA_C", True)):
            v = sorted(((a[k], c) for c, a in A.items() if a[k] is not None), reverse=rev)[:15]
            L += [f"### {title}", "", "| configuration | value | runs | episodes |", "|---|---|---|---|"]
            L += [f"| {c} | {fmt(k, x)} | {A[c]['runs']} | {A[c]['ep']} |" for x, c in v] + [""]
        L += [f"## 4. Shares of configurations under A, {fl}", "", "| column | >= 0.99 | >= 0.95 | >= 0.90 | configurations |", "|---|---|---|---|---|"]
        for k in ("P_C", "AON"):
            v = [a[k] for a in A.values() if a[k] is not None]
            L.append(f"| {dict((x[0], x[1]) for x in COLS)[k]} | " + " | ".join(f"{np.mean(np.array(v) >= t):.3f} ({sum(np.array(v) >= t)})" for t in (0.99, 0.95, 0.90)) + f" | {len(v)} |")
        L += ["", f"## 5. A vs B differences > 0.01 (ratios) or > 20 ms (delays), our detector, {fl}", ""]
        for k, l, _n in COLS:
            thr = 0.020 if k in ("D50", "D90") else 0.01
            if k.startswith("FA"):
                continue
            diff = sorted(((abs(A[c][k] - B[c][k]), c, A[c][k], B[c][k]) for c in A if A[c][k] is not None and B[c][k] is not None
                           and abs(A[c][k] - B[c][k]) > thr), reverse=True)
            sa, sb = summ([A[c][k] for c in A]), summ([B[c][k] for c in B])
            L.append(f"- {l}: summary mean A {fmt(k, sa['mean']) if sa else '-'} vs B {fmt(k, sb['mean']) if sb else '-'}; "
                     f"{len(diff)} configurations differ: " + (", ".join(f"{c} ({fmt(k, a)} vs {fmt(k, b)}, {A[c]['runs']} runs)" for _d, c, a, b in diff[:12])
                                                               + (" …" if len(diff) > 12 else "") if diff else "none"))
        L.append("")
    # 6. groups, short form
    C = {c["cell"]: c for c in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}

    def U(r):
        m = re.search(r"U ([0-9.]+)", C.get(R.cell(r["run"]), {}).get("background", ""))
        return m.group(1) if m else None
    by = lambda pred, rs=mainr: [r for r in rs if pred(r)]  # noqa: E731
    groups = [(f"queue {q}", by(lambda r, q=q: r["aqm"] == q)) for q in ("pfifo", "codel", "pie", "fq_codel", "red", "mixab")]
    groups += [(f"U {u}", by(lambda r, u=u: U(r) == u)) for u in sorted({U(r) for r in mainr if U(r)}, key=float)]
    groups += [("Copa", by(lambda r: "copa" in r["run"])), ("BBR", by(lambda r: "copa" not in r["run"]))]
    groups += [("15 fps (M5 fps15)", by(lambda r: "fps15" in r["run"])), ("30 fps siblings", by(lambda r: R.cell(r["run"]) in R.R3.O.SIB30)),
               ("60 fps (M5 fps60)", by(lambda r: "fps60" in r["run"]))]
    for e, sib in (("E1 sburst", "v4-A2-sburst-def-"), ("E2 hhier", "v4-A4-hhier-def-")):
        ek = [r for r in K6 if r["run"].startswith("v4-" + e.split()[0])]
        qs = sorted({r["aqm"] for r in ek})
        groups += [(f"{e} GOP 0.5 s (K6)", [r for r in ek if "gop500" in r["run"]]),
                   (f"{e} GOP 1 s (main default {'/'.join(qs)})", [r for r in mainr if r["run"].startswith(sib) and r["aqm"] in qs]),
                   (f"{e} GOP 2 s (K6)", [r for r in ek if "gop2000" in r["run"]])]
    jit = [("T2 jit 2 ms", "v4-T2-sburst-jit2-"), ("T2 jit 5 ms", "v4-T2-sburst-jit5-"), ("T2 jit 10 ms", "v4-T2-sburst-jit10-"),
           ("v3-M12 jitfwd", "v3-M12-sburst-jitfwd-"), ("v3-M12 jitrev", "v3-M12-sburst-jitrev-"), ("v4-M m12 jitfwd", "v4-M-sburst-m12-jitfwd-"),
           ("v4-M m12 jitrev", "v4-M-sburst-m12-jitrev-")]
    groups += [(n, by(lambda r, p=p: r["run"].startswith(p))) for n, p in jit]
    groups += [("sibling v4-A2 def pfifo + CoDel", by(lambda r: R.cell(r["run"]) in ("v4-A2-sburst-def-pfifo", "v4-A2-sburst-def-codel"))),
               ("sibling v3-C2 s030u070 pfifo", by(lambda r: R.cell(r["run"]) == "v3-C2-sburst-s030u070-pfifo"))]
    for fl, flt in (R.ALL, R.NOC):
        L += [f"## 6. Groups, our detector, {fl} (short form; A / B = mean / median over configurations)", "",
              "| group | runs | cfg | " + " | ".join(f"{dict((x[0], x[1]) for x in COLS)[k]} P / A mean / A med / B mean / B med" for k in SHORT) + " |",
              "|---|---|---|" + "---|" * len(SHORT)]
        for name, rs in groups:
            if not rs:
                L.append(f"| {name} | 0 | 0 |" + " - |" * len(SHORT))
                continue
            P, A, B, _d = compute(rs, "f6:n6", flt)
            cells = []
            for k in SHORT:
                sa, sb = summ([a[k] for a in A.values()]), summ([b[k] for b in B.values()])
                cells.append(f"{fmt(k, P[k])} / {fmt(k, sa['mean']) if sa else '-'} / {fmt(k, sa['p50']) if sa else '-'} / "
                             f"{fmt(k, sb['mean']) if sb else '-'} / {fmt(k, sb['p50']) if sb else '-'}")
            L.append(f"| {name}{R.few(P['runs'])} | {P['runs']} | {len(A)} | " + " | ".join(cells) + " |")
        L.append("")
    (out / "rpool.md").write_text("\n".join(L) + "\n")
    with open(out / "rpool-config.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(csvrows[0]))
        w.writeheader()
        w.writerows(csvrows)
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    out = Path(a[a.index("--out") + 1]).resolve()
    assert not str(out).startswith(("/tmp", str(P1.parents[1].resolve()))), "output must be outside /tmp and quiclab"
    main(out)
