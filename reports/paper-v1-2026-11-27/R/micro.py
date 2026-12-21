#!/usr/bin/env python3
"""Micro-benchmark tables for grouping (task 2026-11-30). Reading only: rows with the end entry (cache root), the
scenario inventory S1/s1-cells.csv (factors of every cell, measured from the plans), R/cfg.py's measures.
Reading instant: each leaf's last own event; way A inside each configuration (its repetitions' leaves pooled).

Factors compared (from s1-cells.csv): topology shape (name without the low-rendition 'L', leaves x clients per leaf),
upstream link shaped, bitrate set, plan type (first words of the planned timing), queue, controller, s, U, background
mode, GOP, I/P, fps, base RTT set, sender queue, adaptation. A configuration is a one-change row when it differs from
a default cell in exactly one of these. The default cells: two-level tree, two leaves of four, shaped upstream, BBR,
pfifo / CoDel, of the v4 setting (v4-A4-hhier-def, U 0.5, low rendition set) and of the v3 setting (v3-C7-hhier-s030,
U 0.7, standard set); each configuration is compared with the nearest one.

    micro.py   -> R/micro.md, R/micro.csv (one-change table), R/micro-agg.csv (aggregated table)
"""
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(HERE)]
import cfg as CF  # noqa: E402  (measure, entries, cfg_of)

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
DEFAULTS = ["v4-A4-hhier-def-pfifo", "v4-A4-hhier-def-codel", "v3-C7-hhier-s030-pfifo", "v3-C7-hhier-s030-codel"]
FACTORS = ("shape", "up shaped", "bitrates", "plan", "queue", "cc", "s", "U", "background", "GOP", "I/P", "fps",
           "base RTT", "sender queue", "adaptation")
BASES = [("dcw", "DCW"), ("hayes", "Hayes"), ("rfc8382", "RFC 8382")]
POOLED = ("emulation", "emulation, held-out")


def cell_of(c):
    return re.sub(r"^HO-K\d-", "", c)


def factors(r):
    m = re.match(r"(\w+) \(s ([\d.]*), U ([\d.]+)", r["background"])
    sh = r["shaped_links"]
    topo = re.sub(r"L$", "", r["topology"])
    if topo == "T-PARk" and r["leaves"] == "2":
        topo = "T-SPLIT4"          # same shape: two leaves of four behind an unshaped upstream link
    return {"shape": (topo, r["leaves"], r["clients_per_leaf"]),
            "up shaped": any(x.startswith(("up:", "root:")) for x in sh.split()),
            "bitrates": r["bitrates_kbps"], "plan": " ".join(r["timing_planned"].split()[:3]),
            "queue": r["queues"], "cc": r["cc"], "s": m.group(2) if m else "", "U": m.group(3) if m else "",
            "background": m.group(1) if m else r["background"], "GOP": r["gop_ms"], "I/P": r["ip_ratio"], "fps": r["fps"],
            "base RTT": r["base_rtt_ms"], "sender queue": r["sender_queue_ms"], "adaptation": r["adaptation"]}


def diff(a, b):
    return [f for f in FACTORS if a[f] != b[f]]


def per_config(rows):
    by = defaultdict(list)
    for r in rows:
        by[CF.cfg_of(r["run"])].append(r)
    out = {}
    for c, rs in by.items():
        x = {"runs": len(rs), "set": rs[0]["set"]}
        A = CF.measure([e for r in rs for e in CF.entries(r, "v2", None)])
        x["ours"] = A
        x["k1"] = CF.measure([e for r in rs for e in CF.entries(r, "v2", 1)])
        x["k3"] = CF.measure([e for r in rs for e in CF.entries(r, "v2", 3)])
        o = sum(r["methods"]["v2"]["frag"]["outside"] for r in rs)
        n = sum(r["methods"]["v2"]["frag"]["clients"] for r in rs)
        x["strict_out_end"] = o / n if n else None
        for m, _lab in BASES:
            x[m] = CF.measure([e for r in rs if m in r["methods"] for e in CF.entries(r, m, None)])
        x["sizes"] = {sz: {meth: CF.measure([(s_, e) for r in rs if meth in r["methods"] for (s_, e) in CF.entries(r, meth, None)
                                             if lo <= s_ <= hi]) for meth in ("v2", "dcw")}
                      for sz, (lo, hi) in {"2": (2, 2), "3-4": (3, 4), "5-8": (5, 8), ">=9": (9, 10 ** 6)}.items()}
        x["leaves_n"] = {sz: sum(1 for r in rs for (s_, e) in CF.entries(r, "v2", None) if lo <= s_ <= hi)
                         for sz, (lo, hi) in {"2": (2, 2), "3-4": (3, 4), "5-8": (5, 8), ">=9": (9, 10 ** 6)}.items()}
        out[c] = x
    return out


def family(c, f):
    p = f["plan"]
    if "hconc" in c:
        return "concurrent"
    if "hshift" in c:
        return "shifting bottleneck"
    if "hchurn" in c:
        return "join and leave"
    if "hsparse" in c:
        return "sparse"
    if "hjoin" in c:
        return "viewer join"
    if "llong" in c:
        return "long surges"
    if "hytb" in c:
        return "set-up of Hayes et al. (TEACUP)"
    if p.startswith("independent per"):
        return "independent"
    if "gsize" in c:
        return "group size (single-target surges)"
    if "shuffled" in p:
        return "sequential"
    return "other: " + p


def f3(x):
    return "-" if x is None else f"{x:.3f}"


def main():
    S = {r["cell"]: r for r in csv.DictReader(open(P1 / "S1" / "s1-cells.csv")) if r["status"] == "campaign"}
    allrows = [json.loads(x) for x in (ROOT / "s2c" / "rows-emu-end.jsonl").read_text().splitlines() if x.strip()]
    allrows = [r for r in allrows if "error" not in r]
    PC = per_config(allrows)
    F = {c: factors(S[cell_of(c)]) for c in PC}
    D = {d: factors(S[d]) for d in DEFAULTS}
    L = ["Factors from S1/s1-cells.csv [measured from the plans]; the one-change classification over the factor list in "
         "the script header [my reading of 'one factor'].", "",
         "Default cells: " + "; ".join(f"{d} ({D[d]['shape'][0]}, {D[d]['shape'][1]} x {D[d]['shape'][2]}, queue {D[d]['queue']}, "
                                         f"U {D[d]['U']}, s {D[d]['s']}, bitrates {D[d]['bitrates']})" for d in DEFAULTS) + ".", ""]
    rows_out, more = [], []
    for c in sorted(PC):
        if cell_of(c) in DEFAULTS:
            near, dl = cell_of(c), []
        else:
            cand = sorted(((len(diff(F[c], D[d])), 0 if F[c]["queue"] == D[d]["queue"] else 1,
                           0 if D[d]["queue"] == "pfifo" else 1, d) for d in DEFAULTS))
            near = cand[0][3]
            dl = diff(F[c], D[near])
        if len(dl) > 1:
            more.append((c, near, dl))
            continue
        x = PC[c]
        what = "default" if not dl else f"{dl[0]}: {D[near][dl[0]]} -> {F[c][dl[0]]}"
        rows_out.append((near, dl[0] if dl else "", c, what, x))
    hdr = ["default", "configuration", "change", "set", "runs", "leaves", "F1", "ARI a", "exact", "exact k=1", "exact k=3",
           "no group of >= 2 (end)"] + [f"{lab} {m}" for _m, lab in BASES for m in ("F1", "exact")]
    L += ["## Table 1. One change at a time (ours; DCW, Hayes, RFC 8382: F1 and exact share). * = fewer than 3 runs.", "",
          "| " + " | ".join(hdr) + " |", "|" + "---|" * len(hdr)]
    csv1 = []
    for near, fac, c, what, x in sorted(rows_out, key=lambda t: (t[0], t[1] != "", t[1], t[2])):
        o = x["ours"]
        vals = [near, c, what, "K6" if x["set"].startswith("K6") else x["set"], f"{x['runs']}{'*' if x['runs'] < 3 else ''}",
                o["leaves"], f3(o["F1"]), f3(o["ARI"]), f3(o["exact"]), f3(x["k1"]["exact"] if x["k1"] else None),
                f3(x["k3"]["exact"] if x["k3"] else None), f3(x["strict_out_end"])]
        for m, _lab in BASES:
            vals += [f3(x[m]["F1"] if x[m] else None), f3(x[m]["exact"] if x[m] else None)]
        L.append("| " + " | ".join(str(v) for v in vals) + " |")
        csv1.append(vals)
    L += ["", "Configurations that differ from every default cell in more than one factor (nearest default, factors):", ""]
    one = {r[2] for r in rows_out}
    for c, near, dl in more:
        L.append(f"- {c} ({PC[c]['runs']} runs): vs {near}: " + "; ".join(f"{f} {D[near][f]} -> {F[c][f]}" for f in dl))
        refs = sorted((0 if o in one else 1, o) for o in PC if o != c and len(diff(F[c], F[o])) == 1)
        if refs:
            o = refs[0][1]
            f = diff(F[c], F[o])[0]
            x, y = PC[c], PC[o]
            L.append(f"  - one change from {o} ({f}: {F[o][f]} -> {F[c][f]}): ours F1 {f3(y['ours']['F1'])} -> {f3(x['ours']['F1'])}, "
                     f"exact {f3(y['ours']['exact'])} -> {f3(x['ours']['exact'])}; DCW F1 {f3(y['dcw']['F1'] if y['dcw'] else None)} -> "
                     f"{f3(x['dcw']['F1'] if x['dcw'] else None)}; runs {x['runs']}{'*' if x['runs'] < 3 else ''}, leaves {x['ours']['leaves']}")
    # aggregated (the 68 configurations of the 184 runs)
    pooled = {c: x for c, x in PC.items() if x["set"] in POOLED}
    groups = defaultdict(lambda: defaultdict(list))
    for c, x in pooled.items():
        f = F[c]
        q = {"pfifo": "pfifo", "codel": "CoDel", "pie": "PIE", "red": "RED", "fq_codel": "FQ-CoDel", "mixab": "mixed (pfifo + FQ-CoDel)"}.get(f["queue"], f["queue"])
        for dim, key in (("queue", q), ("controller", f["cc"].upper() if f["cc"] == "bbr" else f["cc"].capitalize()),
                         ("load U", f["U"]), ("video share s", f["s"]), ("family", family(c, f))):
            groups[dim][key].append(c)
    agg, csv2 = [], []
    L += ["", "## Table 2. Aggregated, mean over configurations (way A), last own event; the 68 configurations of the 184 runs", "",
          "| split | value | configurations | runs | leaves | ours F1 | ours ARI a | ours exact | DCW F1 | DCW ARI a | DCW exact |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for dim in ("queue", "controller", "load U", "video share s", "family"):
        for key, cs in sorted(groups[dim].items()):
            ours = [pooled[c]["ours"] for c in cs if pooled[c]["ours"]]
            dc = [pooled[c]["dcw"] for c in cs if pooled[c]["dcw"]]
            v = [dim, key, len(cs), sum(pooled[c]["runs"] for c in cs), sum(pooled[c]["ours"]["leaves"] for c in cs)]
            v += [f3(np.mean([o[m] for o in ours])) for m in ("F1", "ARI", "exact")]
            v += [f3(np.mean([o[m] for o in dc])) for m in ("F1", "ARI", "exact")]
            L.append("| " + " | ".join(str(a) for a in v) + " |")
            csv2.append(v)
    for sz in ("2", "3-4", "5-8", ">=9"):
        cs = [c for c, x in pooled.items() if x["sizes"][sz]["v2"]]
        ours = [pooled[c]["sizes"][sz]["v2"] for c in cs]
        dc = [pooled[c]["sizes"][sz]["dcw"] for c in cs if pooled[c]["sizes"][sz]["dcw"]]
        v = ["leaf size (clients)", sz, len(cs), sum(pooled[c]["runs"] for c in cs), sum(pooled[c]["leaves_n"][sz] for c in cs)]
        v += [f3(np.mean([o[m] for o in ours])) if ours else "-" for m in ("F1", "ARI", "exact")]
        v += [f3(np.mean([o[m] for o in dc])) if dc else "-" for m in ("F1", "ARI", "exact")]
        L.append("| " + " | ".join(str(a) for a in v) + " |")
        csv2.append(v)
    L += ["", "Family mapping [my reading]: sequential = shuffled single-target and combined surges (two- and three-level "
          "trees and their one-change cells); independent = independent schedules per link or per leaf; the others by name."]
    with open(HERE / "micro.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(hdr)
        w.writerows(csv1)
    with open(HERE / "micro-agg.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["split", "value", "configurations", "runs", "leaves", "ours F1", "ours ARI a", "ours exact", "DCW F1",
                    "DCW ARI a", "DCW exact"])
        w.writerows(csv2)
    (HERE / "micro.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
