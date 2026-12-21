#!/usr/bin/env python3
"""Where the GCC-overuse detectors (B, C held) beat ours (CUSUM) and where ours wins: detection and grouping by half, queue,
controller and scenario family. Reading only: gco-INDEP-ack33w6/det.jsonl (ours, B, C rows of R/gco-cdet.sh) and the
grouping rows of R/gco_cgrp_md.py. Measures are the existing ones (gccadapt.cols = rnew.measures; gco_report.grp = cfg.py).
    gcc_vs_ours.py   -> R/gcc-vs-ours/{detection,grouping}.csv, R/gcc-vs-ours/data.md"""
import csv
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
os.environ.setdefault("GCO_VARIANT", "INDEP")
os.environ.setdefault("GCO_GCC", "ack33w6")
import cfg as CF  # noqa: E402
import gccadapt as GA  # noqa: E402
import gco  # noqa: E402
import gco_report as G  # noqa: E402
import rnew as RN  # noqa: E402
from gco_cdet_md import load  # noqa: E402
from gco_cgrp_md import SRC, ld  # noqa: E402

CR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
OUT = HERE / "gcc-vs-ours"
DETS = [("f6:n6", "ours"), ("gcc+ourhold-AF1-noF4", "B"), ("gcc+indep-AF1-held", "C")]
DK = ["P_C", "alarm_on", "on_400", "ton_p50_ms", "on_at_harm", "FA_C_starts", "cm_fa_on_clear", "cm_clear_p50"]
GSRC = {"ours": SRC[0][1], "B": SRC[1][1], "C": SRC[2][1]}
GK = ["F1", "ARI", "exact", "ex1", "ex10", "ungrouped_end"]


def groupings(L):
    k = lambda r: L[r]  # noqa: E731
    return [("all", lambda r: "all"), ("half", lambda r: gco.half(CF.cfg_of(r))), ("queue", lambda r: k(r)["queue"]),
            ("controller", lambda r: k(r)["cc"]), ("family", lambda r: k(r)["family"])]


def main():
    OUT.mkdir(exist_ok=True)
    M = RN.meta()
    L = {r["run"]: r for r in csv.DictReader(open(HERE / "lists-final.csv"))}
    det = load(CR / "gco-INDEP-ack33w6" / "det.jsonl")
    drows = []
    for gname, key in groupings(L):
        by = defaultdict(list)
        for r in det:
            by[key(r["run"])].append(r)
        for g, rs in sorted(by.items()):
            for d, n in DETS:
                c = GA.cols(rs, d, M)
                drows.append({"by": gname, "group": g, "runs": len(rs), "cfg": len({CF.cfg_of(r["run"]) for r in rs}),
                              "det": n, **{x: c.get(x) for x in DK}})
    R = {n: ld(p) for n, p in GSRC.items()}
    common = set.intersection(*map(set, R.values()))
    grows = []
    for gname, key in groupings(L):
        by = defaultdict(list)
        for r in common:
            by[key(r)].append(r)
        for g, rs in sorted(by.items()):
            for n in GSRC:
                p = G.grp([R[n][r] for r in rs], "v2")
                grows.append({"by": gname, "group": g, "runs": len(rs), "cfg": len(p), "det": n,
                              **{x: G.mean_of(p, x)[0] for x in GK},
                              "exact_n": sum(v["exact_n"] for v in p.values()), "leaves": sum(v["leaves"] for v in p.values())})
    for name, rows in (("detection", drows), ("grouping", grows)):
        with open(OUT / f"{name}.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    T = ["# Ours vs B vs C: data tables (R/gcc_vs_ours.py)", ""]
    for name, rows, keys in (("Detection", drows, DK), ("Grouping", grows, GK)):
        T += [f"## {name}", "", "| by | group | runs | cfg | det | " + " | ".join(keys) + " |", "|---" * (5 + len(keys)) + "|"]
        for x in rows:
            T.append(f"| {x['by']} | {x['group']} | {x['runs']} | {x['cfg']} | {x['det']} | " +
                     " | ".join("-" if x[k] is None else f"{x[k]:.3f}" for k in keys) + " |")
        T.append("")
    (OUT / "data.md").write_text("\n".join(T) + "\n")
    print("detection rows", len(drows), "grouping rows", len(grows), "common grouping runs", len(common))


if __name__ == "__main__":
    main()
