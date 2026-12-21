#!/usr/bin/env python3
"""Grouping results with every configuration counted once (task 2026-11-30). Reading only, from the rebuilt rows
(cache root s2c/rows-emu-end.jsonl, s2f/rows-arr-end.jsonl). Emulation pooled 184.

Configuration = run name without its -rN suffix and its .aN attempt suffix (sim-...-r1.a2 and sim-...-r2 = one
configuration). cfg_of below is the single rule; other reports import it.
Reading instant: each leaf's last own event (ownsnap, max own-event key); end of the run (key 0) for exact groups only.
Per leaf entry: exact, rp (recall part), pp (precision part), unplaced share of the leaf's clients (field 5), ARI a.
  F1: P = size-weighted mean of pp, R likewise, F1 = 2PR / (P + R) over the leaves pooled (as fb_report.own_fb).
  ARI a: size-weighted mean.  exact: plain share exact leaves / leaves.  outside: size-weighted unplaced share.
P: pooled over all leaves of all runs.  A: per configuration pool its runs' leaves, then summarise across
configurations.  B: per run compute, average the runs of a configuration, then summarise.
Strict outside (clients of the run in no group of >= 2, frag) exists at the end of the run only; given next to it.

    cfg.py   -> R/cfg.md, R/cfg.csv
"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import byk  # noqa: E402

ROOT = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27")
KS = (1, 2, 3, 5, 7, 10, 15, 20, 30, 40, 50)
MEAS = ("F1", "ARI", "exact", "outside")


def cfg_of(run):
    return re.sub(r"-r\d+(\.a\d+)?$", "", run)


def entries(r, m, key):
    """(size, entry) per leaf at key: None = last own event, 0 = end of run, k = after the k-th own event"""
    out = []
    for leaf, snap in r["methods"][m]["ownsnap"].items():
        own = [int(x) for x in snap if x != "0"]
        if key is None:
            if not own:
                continue
            kk = str(max(own))
        else:
            kk = str(key)
        if kk in snap:
            out.append((r["leaves"][leaf], snap[kk]))
    return out


def measure(es):
    if not es:
        return None
    w = sum(s for s, _ in es)
    P = sum(s * e[2] for s, e in es) / w
    R = sum(s * e[1] for s, e in es) / w
    return {"F1": 2 * P * R / (P + R) if P + R else 0.0, "ARI": sum(s * e[6] for s, e in es) / w,
            "exact": sum(bool(e[0]) for _, e in es) / len(es), "exact_n": sum(bool(e[0]) for _, e in es), "leaves": len(es),
            "outside": sum(s * e[5] for s, e in es) / w}


def summ(vals):
    v = np.array([x for x in vals if x is not None], dtype=float)
    if not len(v):
        return None
    return {"mean": v.mean(), "median": float(np.median(v)), "p10": float(np.percentile(v, 10)),
            "p90": float(np.percentile(v, 90)), "n": len(v)}


def fs(s):
    return "-" if s is None else f"{s['mean']:.3f} / {s['median']:.3f} / {s['p10']:.3f} / {s['p90']:.3f} ({s['n']})"


def main():
    rows = {"emu": byk.load(ROOT / "s2c" / "rows-emu-end.jsonl")[0], "arr": byk.load(ROOT / "s2f" / "rows-arr-end.jsonl")[0]}
    cfgs = defaultdict(list)
    for r in rows["emu"]:
        cfgs[cfg_of(r["run"])].append(r["run"])
    reps = defaultdict(int)
    for c, rs in cfgs.items():
        reps[len(rs)] += 1
    L = [f"Configurations: {len(cfgs)} from {len(rows['emu'])} runs; repetitions per configuration: " +
         ", ".join(f"{k} runs: {v}" for k, v in sorted(reps.items())) + ".", ""]
    res = {}          # (method label) -> cfg -> dict
    csv_rows = []
    for m, src, lab in byk.METHODS:
        by = defaultdict(list)
        for r in rows[src]:
            if m in r["methods"]:
                by[cfg_of(r["run"])].append(r)
        allA, allE = [], []
        per = {}
        for c, rs in by.items():
            A = measure([x for r in rs for x in entries(r, m, None)])
            Ae = measure([x for r in rs for x in entries(r, m, 0)])
            runB = [measure(entries(r, m, None)) for r in rs]
            runB = [x for x in runB if x]
            B = {k: float(np.mean([x[k] for x in runB])) for k in MEAS} if runB else None
            runBe = [x for x in (measure(entries(r, m, 0)) for r in rs) if x]
            Be = float(np.mean([x["exact"] for x in runBe])) if runBe else None
            Ak = {k: measure([x for r in rs for x in entries(r, m, k)]) for k in KS}
            per[c] = {"runs": len(rs), "A": A, "B": B, "A_end": Ae, "B_end_exact": Be, "Ak": Ak}
            row = [c, lab, len(rs), A["leaves"] if A else 0]
            row += [None if A is None else round(A[k], 4) for k in MEAS]
            row += [None if B is None else round(B[k], 4) for k in MEAS]
            row += [None if Ae is None else round(Ae["exact"], 4), None if Be is None else round(Be, 4)]
            for meas in ("exact", "F1", "ARI"):
                row += [None if Ak[k] is None else round(Ak[k][meas], 4) for k in KS]
            row += [0 if Ak[k] is None else Ak[k]["leaves"] for k in KS]
            csv_rows.append(row)
        res[lab] = per
        # pooled P
        Pm = measure([x for r in rows[src] if m in r["methods"] for x in entries(r, m, None)])
        Pe = measure([x for r in rows[src] if m in r["methods"] for x in entries(r, m, 0)])
        so = byk_strict(rows[src], m)
        res[lab]["_P"] = (Pm, Pe, so)
    # item 1
    L += ["## 1. Last own event: P / A / B (A and B: mean / median / p10 / p90 (configurations))", ""]
    for meas, name in (("F1", "F1"), ("ARI", "ARI a"), ("exact", "exact share (plain)"), ("outside", "unplaced share of the leaf's clients")):
        L += [f"### {name}", "", "| method | P | A | B |", "|---|---|---|---|"]
        for _m, _s, lab in byk.METHODS:
            per = {c: v for c, v in res[lab].items() if c != "_P"}
            Pm = res[lab]["_P"][0]
            L.append(f"| {lab} | {Pm[meas]:.3f} | {fs(summ(v['A'][meas] if v['A'] else None for v in per.values()))} | "
                     f"{fs(summ(v['B'][meas] if v['B'] else None for v in per.values()))} |")
        L.append("")
    L += ["### End of the run: exact share (plain) and strict outside (clients of the run in no group of >= 2, frag)", "",
          "| method | P exact | A exact | B exact | P strict outside | A strict outside | B strict outside |", "|---|---|---|---|---|---|---|"]
    for m, src, lab in byk.METHODS:
        per = {c: v for c, v in res[lab].items() if c != "_P"}
        Pm, Pe, so = res[lab]["_P"]
        sa, sb = defaultdict(lambda: [0, 0]), defaultdict(list)
        for r in rows[src]:
            if m in r["methods"]:
                f = r["methods"][m]["frag"]
                sa[cfg_of(r["run"])][0] += f["outside"]
                sa[cfg_of(r["run"])][1] += f["clients"]
                sb[cfg_of(r["run"])].append(f["outside"] / f["clients"])
        L.append(f"| {lab} | {Pe['exact']:.3f} ({Pe['exact_n']}/{Pe['leaves']}) | {fs(summ(v['A_end']['exact'] if v['A_end'] else None for v in per.values()))} | "
                 f"{fs(summ(v['B_end_exact'] for v in per.values()))} | {so:.3f} | {fs(summ(o / c for o, c in sa.values()))} | "
                 f"{fs(summ(float(np.mean(v)) for v in sb.values()))} |")
    # item 2
    L += ["", "## 2. Exact share after k own events: P (plain counts) and A (mean / median / p10 / p90 (configurations))", "",
          "| method | " + " | ".join(f"k = {k} P | k = {k} A" for k in KS) + " |", "|---|" + "---|---|" * len(KS)]
    for m, src, lab in byk.METHODS:
        cells = []
        for k in KS:
            Pk = measure([x for r in rows[src] if m in r["methods"] for x in entries(r, m, k)])
            per = {c: v for c, v in res[lab].items() if c != "_P"}
            cells += [f"{Pk['exact_n']}/{Pk['leaves']} ({Pk['exact']:.3f})", fs(summ(v["Ak"][k]["exact"] if v["Ak"][k] else None for v in per.values()))]
        L.append(f"| {lab} | " + " | ".join(cells) + " |")
    # item 3
    ours = {c: v for c, v in res["ours (grouping v2)"].items() if c != "_P" and v["A"]}
    for meas, name in (("F1", "F1"), ("exact", "exact share")):
        L += ["", f"## 3. Ours under A: 15 configurations with the lowest {name}", "",
              "| configuration | value | runs | leaves |", "|---|---|---|---|"]
        for c, v in sorted(ours.items(), key=lambda kv: (kv[1]["A"][meas], kv[0]))[:15]:
            L.append(f"| {c} | {v['A'][meas]:.3f} | {v['runs']} | {v['A']['leaves']} |")
    # item 4
    L += ["", "## 4. Configurations in which every group is exact (A, all leaves of all repetitions)", "",
          "| method | last own event | end of the run |", "|---|---|---|"]
    for lab in ("ours (grouping v2)", "DCW"):
        per = {c: v for c, v in res[lab].items() if c != "_P"}
        a = [v for v in per.values() if v["A"]]
        e = [v for v in per.values() if v["A_end"]]
        na, ne = sum(v["A"]["exact"] == 1.0 for v in a), sum(v["A_end"]["exact"] == 1.0 for v in e)
        L.append(f"| {lab} | {na} / {len(a)} ({na / len(a):.3f}) | {ne} / {len(e)} ({ne / len(e):.3f}) |")
    # item 5
    L += ["", "## 5. Configurations where a baseline has a higher F1 than ours under A (last own event)", ""]
    for lab in ("DCW", "Hayes et al. (corrected)", "RFC 8382 SBD (corrected)"):
        per = res[lab]
        hit = sorted((c, per[c]["A"]["F1"], ours[c]["A"]["F1"]) for c in ours if c in per and per[c]["A"] and per[c]["A"]["F1"] > ours[c]["A"]["F1"])
        L.append(f"- {lab}: {len(hit)}" + (": " + "; ".join(f"{c} ({b:.3f} vs {o:.3f})" for c, b, o in hit) if hit else ""))
    # item 6
    L += ["", "## 6. Ours: configurations where A and B differ by more than 0.01", "",
          "| configuration | runs | measure | A | B | per-run values |", "|---|---|---|---|---|---|"]
    by = defaultdict(list)
    for r in rows["emu"]:
        by[cfg_of(r["run"])].append(r)
    for c, v in sorted(ours.items()):
        for meas in ("F1", "ARI", "exact", "outside"):
            if v["B"] and abs(v["A"][meas] - v["B"][meas]) > 0.01:
                pr = [measure(entries(r, "v2", None)) for r in by[c]]
                L.append(f"| {c} | {v['runs']} | {meas} | {v['A'][meas]:.3f} | {v['B'][meas]:.3f} | " +
                         ", ".join(f"{x[meas]:.3f} ({x['leaves']} leaves)" for x in pr if x) + " |")
    with open(HERE / "cfg.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["configuration", "method", "runs", "leaves_last_own", "F1_A", "ARI_A", "exact_A", "unplaced_A",
                    "F1_B", "ARI_B", "exact_B", "unplaced_B", "exact_end_A", "exact_end_B"] + [f"{meas}_k{k}_A" for meas in ("exact", "F1", "ARI") for k in KS] + [f"leaves_k{k}" for k in KS])
        w.writerows(csv_rows)
    (HERE / "cfg.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def byk_strict(rs, m):
    o = sum(r["methods"][m]["frag"]["outside"] for r in rs if m in r["methods"])
    c = sum(r["methods"][m]["frag"]["clients"] for r in rs if m in r["methods"])
    return o / c if c else float("nan")


if __name__ == "__main__":
    main()
