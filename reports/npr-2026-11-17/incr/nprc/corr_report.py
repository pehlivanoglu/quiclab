#!/usr/bin/env python3
"""Report of corr.py. -> refine/corr/corr.md, sensitivity.csv, figure-tolerance.csv"""
import csv
import json
from collections import Counter, defaultdict

import numpy as np

import chosen as C
import cand as K
import corr as X
import evwin_report as EVR
import fb_report as FB

OUT = X.OUT
M = [json.loads(x) for x in (OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
R = [json.loads(x) for x in (OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
B = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip() and json.loads(x)["cfg"] == K.CFG]
FSR = {json.loads(x)["run"]: json.loads(x) for x in (X.HERE / "refine" / "fa-split" / "rows.jsonl").read_text().splitlines() if x.strip()}
P = json.loads((OUT / "pairs.json").read_text())
C5 = "C5 runs pooled"
SETS = ["emulation", "emulation, held-out"] + list(EVR.SETS[1:])
c5 = sorted({p["set"] for p in R if "-C5-" in p["set"]})
sets = [s for s in SETS if any(p["set"] == s for p in R)] + c5 + [C5]
VARL = {"base": "before the correction", "a": "(a) duplicates ignored", "ab": "(a) + (b) repeats ignored"}
CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))


def inset(p, s):
    return "-C5-" in p["set"] if s == C5 else p["set"] == s


def it(s, var, rd):
    return [(p, x) for p in R if inset(p, s) and p["cfg"] == var for x in p["rows"] if x["reader"] == rd]


def cost(i):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in i])
    return f"{1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f}"


def small(i, lo=2, hi=9):
    vals, nv = [], 0
    for p, x in i:
        for n, sz in p["leaves"].items():
            if lo <= sz <= hi:
                f = x["first"].get(n)
                if f:
                    vals.append(f[1])
                else:
                    nv += 1
    return vals, nv


def cls(i):
    out = []
    for _, lo, hi in CL:
        v, nv = small(i, lo, hi)
        out.append("-" if not v and not nv else (f"{np.median(v):.0f} / {np.percentile(v, 90):.0f}" if v else "- / -") + f"; never {nv}/{len(v) + nv}")
    return out


L = ["# Event-building corrections (user note 2026-11-24e; measurement only)\n", X.__doc__.strip() + "\n",
     "## Duplicates and repeats\n", "| data set | runs | onset records dropped as duplicates (a) | repeats ignored under (b) |", "|---|---|---|---|"]
for s in sets:
    a = [m for m in M if inset(m, s) and m["cfg"] == "a"]
    b = [m for m in M if inset(m, s) and m["cfg"] == "ab"]
    if a:
        L.append(f"| {s} | {len(a)} | {sum(m['dups'] for m in a)} | {sum(m['repeats'] for m in b)} |")
L += ["", "## Pairs for the two-sided reader (emulation development runs; truth members as errw.py)\n",
      "| variant | p_miss | p_fa |", "|---|---|---|"] + [f"| {VARL[v]} | {P[v][0]:.4f} | {P[v][1]:.4f} |" for v in ("base", "a", "ab")] + [""]
L += ["## Events against planned events\n", "| data set | variant | events : planned | planned split | planned with no event | events joining separate congestion |", "|---|---|---|---|---|---|"]
for s in sets:
    for v in ("base", "a", "ab"):
        src = B if v == "base" else [m for m in M if m["cfg"] == v]
        ms = [m for m in src if inset(m, s) and m.get("stats")]
        if ms:
            t = {k: sum(m["stats"][k] for m in ms) for k in ("events", "planned", "planned_split", "planned_none", "joins")}
            L.append(f"| {s} | {VARL[v]} | {t['events']} : {t['planned']} | {t['planned_split']} | {t['planned_none']} | {t['joins']} |")
L += ["", "## Tables: lead row v1 (tolerance 0.05, 95 %); comparison rows v1 with the measured p_fa as counter rate, v1s 0.05 / 95 %, hard, two-sided reader (95 %, the variant's pair)\n",
      "FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event mean / p90; "
      "then the separation event per leaf-size class (median / p90 own events; never / leaves).\n"]
ROWS = (("v1 t0.05 95", "**v1 0.05, 95 %**"), ("v1 t0.05 95 pfpair", "v1 0.05, 95 %, counter rate p_fa of pair"), ("v1s t0.05 95", "v1s 0.05, 95 %"), ("hard", "hard"), ("err 95", "two-sided, 95 %"))
for s in sets:
    L += [f"### {s}\n", "| variant | reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event | "
          + " | ".join(c[0] for c in CL) + " |", "|---|---|---|---|---|---|---|---|" + "---|" * len(CL)]
    for v in ("base", "a", "ab"):
        for rd, lab in ROWS:
            i = it(s, v, rd)
            if i:
                L.append(f"| {VARL[v]} | {lab} | {EVR.fb_row(i)} | {cost(i)} | " + " | ".join(cls(i)) + " |")
    L.append("")
S = []
for s in sets:
    for md in ("v1", "v1s"):
     for v in ("base", "a", "ab"):
        for lv in X.LVS:
            for t in X.TOLS:
                i = it(s, v, f"{md} t{t:g} {lv * 100:g}")
                if not i:
                    continue
                fb = FB.own_fb(i)
                e = [FB.at(x["scores"], "end") for _, x in i]
                vals, nv = small(i)
                S.append({"reader": md, "data_set": s, "variant": v, "level": lv, "tolerance": t, "mean_F1": round(fb["mean"][2], 4),
                          "end_F1": round(fb["end"][2], 4), "end_P": round(fb["end"][0], 4), "groups": sum(z["groups"] for z in e),
                          "true_leaves": sum(sum(1 for q in p["leaves"].values() if q >= 2) for p, _ in i),
                          "small_sep_median": float(np.median(vals)) if vals else "", "small_sep_p90": float(np.percentile(vals, 90)) if vals else "",
                          "small_never": nv, "small_leaves": len(vals) + nv})
with (OUT / "sensitivity.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(S[0]))
    w.writeheader()
    w.writerows(S)
with (OUT / "figure-tolerance.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=["reader", "data_set", "variant", "tolerance", "mean_F1", "small_sep_median", "small_sep_p90", "small_never", "small_leaves"])
    w.writeheader()
    for x in S:
        if x["level"] == 0.95 and x["reader"] == "v1":
            w.writerow({k: x[k] for k in w.fieldnames})
L += ["## Sensitivity (tolerance t = miss tolerance = counter rate); sensitivity.csv (v1 and v1s), figure-tolerance.csv (v1, 95 %)\n",
      "Cells: mean F1 / end F1 / end P / groups; leaves < 10: separation median (never).\n"]
for md, v in [(md, v) for md in ("v1", "v1s") for v in ("base", "a", "ab")]:
    L += [f"### {md}, {VARL[v]}\n", "| data set | level | " + " | ".join(f"{t:g}" for t in X.TOLS) + " |", "|---|---|" + "---|" * len(X.TOLS)]
    for s in sets:
        for lv in X.LVS:
            cells = []
            for t in X.TOLS:
                x = next((x for x in S if x["reader"] == md and x["data_set"] == s and x["variant"] == v and x["level"] == lv and x["tolerance"] == t), None)
                if x:
                    sm = f"; s{x['small_sep_median']:.0f} ({x['small_never']})" if x["small_leaves"] and x["small_sep_median"] != "" else ""
                    cells.append(f"{x['mean_F1']:.2f}/{x['end_F1']:.2f}/{x['end_P']:.2f}/{x['groups']}{sm}")
            if cells:
                L.append(f"| {s} | {lv * 100:g} | " + " | ".join(cells) + " |")
    L.append("")
L += ["## What the counted false alarms and misses contain (fa_split definitions)\n",
      "| data set | variant | false alarms | (a) own congestion | (b) keyframe | (c) rest | misses | (a) already alarmed | (d) onset in event time, not in event | (b) after close | lateness p50 / p90 s | (c) no onset |",
      "|---|---|---|---|---|---|---|---|---|---|---|---|"]
for s in sets:
    for v in ("base", "a", "ab"):
        if v == "base":
            sp = [FSR[m["run"]] for m in B if inset(m, s) and m["run"] in FSR]
        else:
            sp = [m["split"] for m in M if inset(m, s) and m["cfg"] == v]
        if not sp:
            continue
        fa, ms, lt = Counter(), Counter(), []
        for x in sp:
            fa.update(x["fa"])
            ms.update(x["miss"])
            lt += x["late"]
        nf, nm = sum(fa.values()), sum(ms.values())
        pc = lambda c, n: f"{c} ({c / n:.1%})" if n else "0"  # noqa: E731
        q = f"{np.percentile(lt, 50):.2f} / {np.percentile(lt, 90):.2f}" if lt else "-"
        L.append(f"| {s} | {VARL[v]} | {nf} | {pc(fa['a'], nf)} | {pc(fa['b'], nf)} | {pc(fa['c'], nf)} | {nm} | {pc(ms['a'], nm)} | "
                 f"{pc(ms['d'], nm)} | {pc(ms['b'], nm)} | {q} | {pc(ms['c'], nm)} |")
L += ["", "Base rows: fa_split.py ran on the emulation development runs, the 100 / 300 sets and T4 r1 only.\n",
      "## Measured miss and false-alarm rates per data set (truth members as errw.py)\n",
      "| data set | p_miss before / (a) / (a)+(b) | p_fa before / (a) / (a)+(b) |", "|---|---|---|"]
for s in sets:
    cells = []
    for v in ("base", "a", "ab"):
        src = B if v == "base" else [m for m in M if m["cfg"] == v]
        a = Counter()
        for m in src:
            if inset(m, s) and m.get("counts"):
                a.update(m["counts"])
        cells.append((a["miss"] / a["mem_obs"] if a["mem_obs"] else None, a["fa"] / a["non_obs"] if a["non_obs"] else None))
    if cells[1][0] is not None:
        L.append(f"| {s} | " + " / ".join(f"{c[0]:.4f}" if c[0] is not None else "-" for c in cells) + " | "
                 + " / ".join(f"{c[1]:.4f}" if c[1] is not None else "-" for c in cells) + " |")
(OUT / "corr.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
