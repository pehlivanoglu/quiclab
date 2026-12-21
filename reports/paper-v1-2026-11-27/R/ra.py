#!/usr/bin/env python3
"""TASK 'remaining numbers under the per-configuration mean': way A (repetitions summed per configuration), mean over
configurations, video flows (without sub-ctrl). Reads DIR/f6/rows.jsonl and, for the level curve, DIR/f6/curve-score.jsonl
(f6curve.py score, rebuilt into DIR). Entry rules as R/rpool.py.

    ra.py --out DIR      -> DIR/ra.md, DIR/ra-curve.csv (level curve under A, for R/rfig.py)
"""
from __future__ import annotations

import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rpool as RP  # noqa: E402

R = RP.R
P1 = RP.P1
NOC = R.NOC[1]
COLS7 = ["P_C", "R", "AON", "D50", "D90", "FA_C", "H_L"]
LAB = dict((k, l) for k, l, _n in RP.COLS)


def amean(rs, det, cols=COLS7):
    """{col: (mean over configurations, configurations entering)}, configurations, runs."""
    _P, A, _B, _d = RP.compute(rs, det, NOC)
    out = {}
    for k in cols:
        v = [a[k] for a in A.values() if a[k] is not None]
        out[k] = (float(np.mean(v)) if v else None, len(v))
    return out, len(A), None


def row(name, rs, det="f6:n6", cols=COLS7):
    if not rs:
        return f"| {name} | 0 | 0 |" + " - |" * len(cols)
    m, ncfg, _ = amean(rs, det, cols)
    runs = len({(r["campaign"], r["run"]) for r in rs})
    cell = lambda k: "-" if m[k][0] is None else (RP.fmt(k, m[k][0]) + (f" ({m[k][1]})" if m[k][1] != ncfg else ""))  # noqa: E731
    return f"| {name}{R.few(runs)} | {ncfg} | {runs} | " + " | ".join(cell(k) for k in cols) + " |"


def head(first, cols=COLS7):
    return [f"| {first} | cfg | runs | " + " | ".join(LAB[k] for k in cols) + " |", "|---|---|---|" + "---|" * len(cols)]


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
    b4 = {}
    for it in json.load(open(P1.parent / "paper-v1-2026-11-26" / "B4" / "runs.json")):
        b4[(it["path"].rstrip("/").split("/")[-2], it["path"].rstrip("/").split("/")[-1])] = it
    b4r = [r for r in rows if (r["campaign"], r["run"]) in b4 and r["run"] not in rm and r.get("aqm") != "cake"]
    C = {c["cell"]: c for c in csv.DictReader(open(P1 / "S1" / "s1-cells.csv"))}

    def sv(r):
        m = re.search(r"s ([0-9.]+),", C.get(R.cell(r["run"]), {}).get("background", ""))
        return float(m.group(1)) if m else None
    by = lambda pred, rs=mainr: [r for r in rs if pred(r)]  # noqa: E731
    L = ["# Way A (mean over configurations; video flows, without sub-ctrl)", "",
         f"Rows: {out}/f6/rows.jsonl (main {len(mainr)} runs, K6 {len(K6)}, B4 {len(b4r)}). Cells: mean over the configurations "
         "that enter; a number in brackets = configurations entering when fewer than in the cfg column. Entry rules: R/rpool.py.", ""]
    # 1. F6 variants
    L += ["## 1. Parts of the detector (F6 variants), main list", ""] + head("variant")
    for det, name in [("f6:n6", "frozen, n = 6"), ("f6:noF2", "without slope"), ("f6:noloss", "without loss"), ("f6:noF1", "without queueing delay"),
                      ("f6:const", "loss replaced by a constant"), ("f6:nomask", "without BBR masks"), ("f6:cap2h", "cap of g at 2 h"), ("f6:cap8h", "cap of g at 8 h")]:
        L.append(row(name, mainr, det))
    L.append("")
    # 2. level curve
    cs = out / "f6" / "curve-score.jsonl"
    L += ["## 2. Level curve, main list", ""]
    curve = []
    if cs.exists():
        cr = [r for r in R.jl(cs) if "error" not in r]
        L += [f"Rows: {cs} ({len(cr)} runs, errors {sum(1 for x in open(cs) if '\"error\"' in x[:300])}).", ""] + head("n")
        for n in (3, 4, 5, 6, 7, 8, 10, 12):
            det = f"c:n{n}"
            L.append(row(f"n = {n}", cr, det))
            m, ncfg, _ = amean(cr, det, ["D50", "D90", "FA_C", "P_C", "R", "AON", "H_L"])
            curve.append({"n": n, **{k: m[k][0] for k in m}, "cfg": ncfg})
        L.append("")
    else:
        L += ["(needs F6 level-curve scoring rebuilt into " + str(cs) + ")", ""]
    # 3. s and GOP
    L += ["## 3. Video share s and GOP", ""] + head("group")
    for s in sorted({sv(r) for r in mainr if sv(r) is not None}):
        L.append(row(f"s {s:g}", by(lambda r, s=s: sv(r) == s)))
    for e, sib in (("E1 sburst", "v4-A2-sburst-def-"), ("E2 hhier", "v4-A4-hhier-def-")):
        ek = [r for r in K6 if r["run"].startswith("v4-" + e.split()[0])]
        qs = sorted({r["aqm"] for r in ek})
        L.append(row(f"{e} GOP 0.5 s (K6)", [r for r in ek if "gop500" in r["run"]]))
        L.append(row(f"{e} GOP 1 s (main default {'/'.join(qs)})", [r for r in mainr if r["run"].startswith(sib) and r["aqm"] in qs]))
        L.append(row(f"{e} GOP 2 s (K6)", [r for r in ek if "gop2000" in r["run"]]))
    L += ["", "s: from S1 'background'; runs without s are left out (v3-C3b-sburst-legacy-pfifo, 2 runs).", ""]
    # 4. Copa
    L += ["## 4. Copa", ""] + head("group")
    copa = by(lambda r: "copa" in r["run"])
    L.append(row("Copa, all", copa))
    L.append(row("Copa without v4-C1-sjoin-copa-pfifo", [r for r in copa if R.cell(r["run"]) != "v4-C1-sjoin-copa-pfifo"]))
    L.append("")
    # 5. without slow rise
    cols12 = [k for k, _l, _n in RP.COLS]
    join = by(lambda r: r["type"] in ("sjoin", "hjoin"))
    rest = by(lambda r: r["type"] not in ("sjoin", "hjoin"))
    L += ["## 5. Without the slow-rise configurations (sjoin, hjoin)", "",
          f"Left out: {len({R.cell(r['run']) for r in join})} configurations, {len(join)} runs: {', '.join(sorted({R.cell(r['run']) for r in join}))}.", ""]
    L += head("detector", cols12)
    for det, name in (("f6:n6", "ours, all"), ("f6:n6", "ours, without slow rise"), ("D2-gcc", "GCC, all"), ("D2-gcc", "GCC, without slow rise")):
        L.append(row(name, mainr if name.endswith("all") else rest, det, cols12))
    L.append("")
    # 6. shifted
    byc = defaultdict(list)
    for r in mainr:
        byc[R.cell(r["run"])].append(r)
    sh = defaultdict(list)
    for c, g in byc.items():
        a = R.agg(g, "f6:n6", NOC)
        y = R.m(a)
        if a["ep"] > 0 and a.get("s_on") and a["s_n"] > 0:
            for k in ("S_C", "S_O", "S_G1"):
                if y[k] is not None and np.isfinite(y[k]):
                    sh[k].append(y[k])
    yP = R.m(R.agg(mainr, "f6:n6", NOC))
    L += ["## 6. Shifted alarms (100 shifts per flow), our detector, main list", "", "| | pooled | A mean | A median | configurations |", "|---|---|---|---|---|"]
    for k, l in (("S_C", "shifted P rule C"), ("S_O", "shifted P rule O"), ("S_G1", "shifted GT1 P")):
        v = sh[k]
        L.append(f"| {l} | {yP[k]:.3f} | {np.mean(v):.3f} | {np.median(v):.3f} | {len(v)} |")
    L.append("")
    # 7. weak-spot families
    fam = lambda f: [r for r in b4r if b4[(r["campaign"], r["run"])]["family"] == f]  # noqa: E731
    COLS9 = ["P_C", "P_O", "R", "AON", "D50", "D90", "FA_C", "FA_O", "H_L"]
    L += ["## 7. Weak-spot families", ""] + head("family", COLS9)
    L.append(row("slow rise (sjoin + hjoin), main", join, "f6:n6", COLS9))
    L.append(row("FQ-CoDel, main", by(lambda r: r["aqm"] == "fq_codel"), "f6:n6", COLS9))
    L.append(row("random loss (nloss + neglossh), B4", [r for r in b4r if "-nloss-" in r["run"] or "-neglossh-" in r["run"]], "f6:n6", COLS9))
    L.append(row("persistent overload (spersist + g-persist), main", by(lambda r: r["type"] in ("spersist", "g-persist")), "f6:n6", COLS9))
    L.append(row("load U 0.85 (calm), B4", fam("load U 0.85"), "f6:n6", COLS9))
    L.append(row("hytb, main", by(lambda r: "-hytb-" in r["run"]), "f6:n6", COLS9))
    L.append("")
    (out / "ra.md").write_text("\n".join(L) + "\n")
    if curve:
        with open(out / "ra-curve.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(curve[0]))
            w.writeheader()
            w.writerows(curve)
    print("\n".join(L))


if __name__ == "__main__":
    a = sys.argv[1:]
    out = Path(a[a.index("--out") + 1]).resolve()
    assert not str(out).startswith(("/tmp", str(P1.parents[1].resolve()))), "output must be outside /tmp and quiclab"
    main(out)
