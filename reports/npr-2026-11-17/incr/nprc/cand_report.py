#!/usr/bin/env python3
"""Report of cand.py (user note 2026-11-24). -> refine/cand/cand.md, sensitivity-gap.csv, fa-sweep.csv"""
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.stats import binom

import cand as K
import chosen as C
import evwin_report as EVR
import fb_report as FB

OUT = K.OUT
P = json.loads((OUT / "pairs.json").read_text())
A = [json.loads(x) for x in (OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
B = [json.loads(x) for x in (C.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
M = [json.loads(x) for x in (C.OUT / "build-rows.jsonl").read_text().splitlines() if x.strip()]
SETS = ["emulation", "emulation, held-out"] + list(EVR.SETS[1:])
allsets = {p["set"] for p in A}
sets = [s for s in SETS if s in allsets] + sorted(allsets - set(SETS))
SIM = [s for s in sets if not s.startswith("emulation")]


def it(src, s, cfg, reader):
    return [(p, x) for p in src if p["set"] == s and p["cfg"] == cfg for x in p["rows"] if x["reader"] == reader]


def cost(i):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in i])
    return f"{1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f}"


(dm, df), (gm, gf) = P["DEV"], P["GAP"]
cnt = defaultdict(lambda: [0, 0, 0, 0])
for m in M:
    if m["set"] == "emulation" and m["cfg"] in ("W1", K.CFG):
        c = m["counts"]
        a = cnt[m["cfg"]]
        a[0] += c["mem_obs"]; a[1] += c["miss"]; a[2] += c["non_obs"]; a[3] += c["fa"]
nruns = len({m["run"] for m in M if m["set"] == "emulation" and m["cfg"] == K.CFG})
L = ["# Candidate closing rule g 0.5 s, cap 1.5 s (user note 2026-11-24; measurement only)\n", K.__doc__.strip() + "\n",
     "## 1a. Pairs (emulation development runs only)\n",
     "| rule | runs | member marks observed | misses | p_miss | non-member marks observed | false alarms | p_fa |", "|---|---|---|---|---|---|---|---|"]
for cfg, lab, (pm, pf) in (("W1", "E1 1.0 s (DEV)", (dm, df)), (K.CFG, "gap 0.5 s, cap 1.5 s (GAP)", (gm, gf))):
    a = cnt[cfg]
    L.append(f"| {lab} | {nruns} | {a[0]} | {a[1]} | {pm:.4f} | {a[2]} | {a[3]} | {pf:.4f} |")
L.append("\nRuns: the 77 emulation development runs listed in refine/chosen/pairs.json (dev_runs).\n")

# 1b sensitivity
S = []
for s in sets:
    for lv in C.LEVELS:
        for f in C.FACTORS:
            i = it(A, s, K.CFG, f"gap x{f:g} {lv * 100:g}")
            if i:
                fb = FB.own_fb(i)
                S.append({"data_set": s, "rule": K.CFG, "level": lv, "factor": f, "p_miss": round(gm * f, 5), "p_fa": round(gf * f, 5),
                          "mean_F1": round(fb["mean"][2], 4), "end_P": round(fb["end"][0], 4), "end_R": round(fb["end"][1], 4),
                          "end_F1": round(fb["end"][2], 4)})
with (OUT / "sensitivity-gap.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(S[0]))
    w.writeheader()
    w.writerows(S)
L += ["## 1b. Sensitivity under g 0.5 s / cap 1.5 s, GAP pair (sensitivity-gap.csv)\n",
      "| data set | level | mean F1 x0.5 / x1 / x2 | end F1 x0.5 / x1 / x2 | end P x0.5 / x1 / x2 |", "|---|---|---|---|---|"]
for s in sets:
    for lv in C.LEVELS:
        r = {x["factor"]: x for x in S if x["data_set"] == s and x["level"] == lv}
        if len(r) == 3:
            L.append(f"| {s} | {lv * 100:g} % | " + " | ".join(" / ".join(f"{r[f][k]:.2f}" for f in C.FACTORS) for k in ("mean_F1", "end_F1", "end_P")) + " |")
L.append("")

# 1c full tables
L += ["## 1c. Full tables\n", "FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event "
      "(mean / p90; shared machine). Own-event rule 'now'.\n"]
for s in sets:
    L += [f"### {s}\n", "| rule | reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event |",
          "|---|---|---|---|---|---|---|---|"]
    for src, cfg, rd, lab in ((B, "W1", "hard", ("E1 1.0 s", "hard b")), (B, "W1", "dev x1 95", ("E1 1.0 s", "error-rate DEV 95")),
                              (B, "W1", "dev x1 99", ("E1 1.0 s", "error-rate DEV 99 (chosen)")),
                              (A, K.CFG, "hard", ("gap 0.5 / cap 1.5", "hard b")), (A, K.CFG, "gap x1 95", ("gap 0.5 / cap 1.5", "error-rate GAP 95")),
                              (A, K.CFG, "gap x1 99", ("gap 0.5 / cap 1.5", "error-rate GAP 99"))):
        i = it(src, s, cfg, rd)
        if i:
            L.append(f"| {lab[0]} | {lab[1]} | {EVR.fb_row(i)} | {cost(i)} |")
    L.append("")

# 2 fa sweep
F = []
for cfg, lab in (("W1", "E1 1.0 s"), (K.CFG, "gap 0.5 / cap 1.5")):
    for fa in K.FAS:
        for lv in (0.95, 0.99):
            i = it(A, "emulation, held-out", cfg, f"fa{fa:.2f} {lv * 100:g}")
            if i:
                fb = FB.own_fb(i)
                e = [FB.at(x["scores"], "end") for _, x in i]
                F.append({"rule": lab, "p_miss": round(dm if cfg == "W1" else gm, 4), "p_fa": fa, "level": lv,
                          "mean_F1": round(fb["mean"][2], 4), "end_P": round(fb["end"][0], 4), "end_R": round(fb["end"][1], 4),
                          "end_F1": round(fb["end"][2], 4), "groups": sum(x["groups"] for x in e)})
with (OUT / "fa-sweep.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(F[0]))
    w.writeheader()
    w.writerows(F)
L += ["## 2. Emulation held-out: false-alarm rate sweep (fa-sweep.csv)\n",
      f"p_miss fixed: {dm:.4f} (DEV) under E1 1.0 s, {gm:.4f} (GAP) under the gap rule. Cells: mean F1 / end P (groups : 238 leaves).\n",
      "| p_fa | E1 1.0 s, 95 % | E1 1.0 s, 99 % | gap rule, 95 % | gap rule, 99 % |", "|---|---|---|---|---|"]
for fa in K.FAS:
    cells = []
    for lab in ("E1 1.0 s", "gap 0.5 / cap 1.5"):
        for lv in (0.95, 0.99):
            x = next((x for x in F if x["rule"] == lab and x["p_fa"] == fa and x["level"] == lv), None)
            cells.append(f"{x['mean_F1']:.2f} / {x['end_P']:.2f} ({x['groups']})" if x else "-")
    L.append(f"| {fa:.2f} | " + " | ".join(cells) + " |")
L.append("")

# 3 first separation by size class
CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))
L += ["## 3. Simulation sets: own event at which a leaf is first separated, by leaf size\n",
      "gscore.Track 'first' = first event after which one reported block equals the leaf's members; value = the leaf's own "
      "events up to then. Cells: median / p90 of that count over leaves separated; share never separated by the end (leaves).\n",
      "| data set | rule | reader | " + " | ".join(c[0] for c in CL) + " |", "|---|---|---|" + "---|" * len(CL)]
for s in SIM:
    for src, cfg, rd, rl, lab in ((B, "W1", "hard", "E1 1.0 s", "hard b"), (B, "W1", "dev x1 95", "E1 1.0 s", "DEV 95"),
                                  (B, "W1", "dev x1 99", "E1 1.0 s", "DEV 99"), (A, K.CFG, "hard", "gap 0.5 / cap 1.5", "hard b"),
                                  (A, K.CFG, "gap x1 95", "gap 0.5 / cap 1.5", "GAP 95"), (A, K.CFG, "gap x1 99", "gap 0.5 / cap 1.5", "GAP 99")):
        i = it(src, s, cfg, rd)
        if not i:
            continue
        cells = []
        for _, lo, hi in CL:
            vals, never = [], 0
            for p, x in i:
                for n, sz in p["leaves"].items():
                    if lo <= sz <= hi:
                        f = x["first"].get(n)
                        if f:
                            vals.append(f[1])
                        else:
                            never += 1
            tot = len(vals) + never
            cells.append("-" if not tot else (f"{np.median(vals):.0f} / {np.percentile(vals, 90):.0f}" if vals else "- / -")
                         + f"; never {never}/{tot}")
        L.append(f"| {s} | {rl} | {lab} | " + " | ".join(cells) + " |")
L.append("")

# 4 block rule limits
L += ["## 4. Block rule limits (arithmetic, errread.RefineErr's rule)\n",
      "A block of n clients with k marked 1 (all n observed) is NOT cut when k <= U(n, p_fa) (few marked: explained by false "
      "alarms) or n - k <= U(n, p_miss) (almost all marked: the unmarked explained by misses); U = binom.ppf(level, n, p). "
      "Cells: k up to which it is not cut / k from which it is not cut again.\n",
      "| n | DEV 95 % | DEV 99 % | GAP 95 % | GAP 99 % |", "|---|---|---|---|---|"]
for n in (40, 100, 300, 1000, 10000):
    cells = []
    for pm, pf in ((dm, df), (gm, gf)):
        for lv in (0.95, 0.99):
            lo = int(binom.ppf(lv, n, pf))
            hi = n - int(binom.ppf(lv, n, pm))
            cells.append(f"<= {lo} / >= {hi}")
    L.append(f"| {n} | " + " | ".join([cells[0], cells[1], cells[2], cells[3]]) + " |")
(OUT / "cand.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
