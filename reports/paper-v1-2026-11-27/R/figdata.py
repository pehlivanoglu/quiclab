#!/usr/bin/env python3
"""Figure data for the course report (request 2026-12-07). Reading only: existing row files of R/rnew.py and R/grp-now.py,
aggregated with their own functions (rnew.measures / rwin.dist, cfg.entries / cfg.measure). No detector or grouping pass.

    figdata.py   -> R/fig-data/{time-to-on-cdf,level-curve,exact-by-k}.csv

Inputs: analysis-cache/paper-v1-2026-11-27/rnew/flows.jsonl (ours + baselines), rnew/parts-flows.jsonl (levels),
rescore/rows-emu.jsonl (grouping). Lists: R/lists-final.csv (D for detection, G for grouping). Group 'all'.
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import rnew  # noqa: E402
import cfg as CF  # noqa: E402

CACHE = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUTD = HERE / "fig-data"
rnew.OUT = CACHE
ALL = lambda k: True  # noqa: E731
BASEN = {"f6:n6": "ours", "D2-gcc": "gcc", "D1-bw": "bbr", "D4-rfc8382": "rfc8382"}


def w(name, hdr, rows):
    with open(OUTD / name, "w", newline="") as fh:
        c = csv.writer(fh)
        c.writerow(hdr)
        c.writerows(rows)
    print("wrote", OUTD / name, len(rows), "rows")


def r4(x):
    return "" if x is None else round(float(x), 4)


def main():
    OUTD.mkdir(exist_ok=True)
    M = rnew.meta()
    base = [r for r in rnew.jl(CACHE / "rnew" / "flows.jsonl") if (r["campaign"], r["run"]) in M]
    # F1: share of periods on within t, mean over configurations (rwin.dist, as table a's on <= columns)
    xs = tuple(round(0.05 * i, 2) for i in range(61))
    D = {}
    for det in BASEN:
        E = rnew.by_cfg(base, M, det, ALL, True)
        D[det] = rnew.W.dist({c: [v for _f, d in L for v in d["ton"]] for c, L in E.items()}, xs)
        print(det, "cfg", D[det]["cfg"], {x: round(D[det]["at"][x], 3) for x in (0.4, 0.6, 1.0)})
    w("time-to-on-cdf.csv", ["t_ms"] + list(BASEN.values()),
      [[int(round(1000 * x))] + [r4(D[d]["at"][x]) for d in BASEN] for x in xs])
    # F2: level curve + baselines
    parts = [r for r in rnew.jl(CACHE / "rnew" / "parts-flows.jsonl") if (r["campaign"], r["run"]) in M]
    rows = []
    for n in range(3, 13):
        if n not in rnew.LEVELS:
            rows.append([n, "NEEDS RUN", "", "", "", "", ""])
            continue
        o = rnew.measures(parts, M, "n6" if n == 6 else f"L{n}", ALL)
        d = o["dist"]
        rows.append([n, "", r4(1000 * d["Q50"]), r4(1000 * d["Q90"]) if d["Q90"] is not None else "", r4(d["at"][0.6]),
                     r4(o["FA_C"][0]), r4(o["FA_O"][0])])
    for det, nm in BASEN.items():
        if det == "f6:n6":
            continue
        o = rnew.measures(base, M, det, ALL)
        d = o["dist"]
        rows.append(["", nm, r4(1000 * d["Q50"]), r4(1000 * d["Q90"]) if d["Q90"] is not None else "", r4(d["at"][0.6]),
                     r4(o["FA_C"][0]), r4(o["FA_O"][0])])
    w("level-curve.csv", ["n", "detector", "p50_ms", "p90_ms", "on600", "fa_c", "fa_o"], rows)
    # F3: exact by own event, mean over configurations (grp-now.py cfg_values form)
    G = {r["run"] for r in csv.DictReader(open(HERE / "lists-final.csv")) if r["G"] == "True"}
    gr = [json.loads(x) for x in (CACHE / "rescore" / "rows-emu.jsonl").read_text().splitlines() if x.strip()]
    gr = [r for r in gr if "error" not in r and r["run"] in G]
    by = defaultdict(list)
    for r in gr:
        by[CF.cfg_of(r["run"])].append(r)
    meth = (("v2", "ours"), ("hayes", "hayes"), ("dcw", "dcw"), ("rfc8382", "rfc8382"))
    out = []
    for k in range(1, 21):
        line = [k]
        for m, _n in meth:
            v = []
            for rs in by.values():
                if all(m in r["methods"] for r in rs):
                    a = CF.measure([x for r in rs for x in CF.entries(r, m, k)])
                    if a is not None:
                        v.append(a["exact"])
            line.append(r4(np.mean(v)) if v else "")
        line.append(sum(len(CF.entries(r, "v2", k)) for r in gr))
        out.append(line)
    print("runs", len(gr), "cfg", len(by))
    w("exact-by-k.csv", ["k"] + [n for _m, n in meth] + ["n_groups"], out)


if __name__ == "__main__":
    main()
