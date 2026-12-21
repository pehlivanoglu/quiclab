#!/usr/bin/env python3
"""Report of v1s_eval.py next to hard, v1 and the current two-sided reader (95 %). -> refine/v1s/v1s.md, sweep.csv"""
import csv
import json
import sys

import numpy as np

import cand as K
import errread3
import evwin_report as EVR
import fb_report as FB
import v1s_eval as VS
import v3eval as VE

R = [json.loads(x) for x in (VS.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
R3 = [json.loads(x) for x in (VE.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
SETS = ["emulation", "emulation, held-out"] + list(EVR.SETS[1:])
allsets = {p["set"] for p in R}
sets = [s for s in SETS if s in allsets] + sorted(allsets - set(SETS))
NAMES = ("hard", "v1 95", "v1s 95", "err 95", "v1s 99")
CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))


def it(src, s, rd):
    return [(p, x) for p in src if p["set"] == s for x in p["rows"] if x["reader"] == rd]


def cost(i):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in i])
    return f"{1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f}"


def cls(i):
    out = []
    for _, lo, hi in CL:
        vals, nv = [], 0
        for p, x in i:
            for n, sz in p["leaves"].items():
                if lo <= sz <= hi:
                    f = x["first"].get(n)
                    if f:
                        vals.append(f[1])
                    else:
                        nv += 1
        tot = len(vals) + nv
        out.append("-" if not tot else (f"{np.median(vals):.0f} / {np.percentile(vals, 90):.0f}" if vals else "- / -") + f"; never {nv}/{tot}")
    return out


pm, pf = json.loads((K.OUT / "pairs.json").read_text())["GAP"]
doc = errread3.__doc__
L = ["# Variant v1s next to hard, v1 and the current two-sided reader (user note 2026-11-24c; measurement only)\n",
     doc[doc.index("v1s ("):doc.index("v2 (")].strip() + "\n",
     f"Event rule g 0.5 s / cap 1.5 s, b marks, GAP pair p_miss {pm:.4f}, p_fa {pf:.4f}; v1s counter rate for a single marked "
     "client: p_fa (FLAG). Own-event rule 'now'.\n", "## Grouping tables\n",
     "FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event mean / p90.\n"]
for s in sets:
    L += [f"### {s} ({len({p['run'] for p in R if p['set'] == s})} runs)\n",
          "| reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event |", "|---|---|---|---|---|---|---|"]
    for rd in NAMES:
        L.append(f"| {rd} | {EVR.fb_row(it(R, s, rd))} | {cost(it(R, s, rd))} |")
    L += ["", "| reader | " + " | ".join(c[0] for c in CL) + " |", "|---|" + "---|" * len(CL)]
    for rd in NAMES:
        L.append(f"| {rd} | " + " | ".join(cls(it(R, s, rd))) + " |")
    L.append("")
F = []
for fa in K.FAS:
    for lv in (95, 99):
        for src, mode in ((R3, "err"), (R3, "v1"), (R, "v1s")):
            i = it(src, "emulation, held-out", f"sweep {mode} fa{fa:.2f} {lv}")
            fb = FB.own_fb(i)
            g = sum(FB.at(x["scores"], "end")["groups"] for _, x in i)
            F.append({"p_miss": round(pm, 4), "p_fa": fa, "level": lv, "reader": mode, "mean_F1": round(fb["mean"][2], 4),
                      "end_P": round(fb["end"][0], 4), "end_F1": round(fb["end"][2], 4), "groups": g})
with (VS.OUT / "sweep.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(F[0]))
    w.writeheader()
    w.writerows(F)
L += ["## Emulation held-out, false-alarm sweep (p_miss GAP). Cells mean F1 / end P (groups : 238)\n",
      "| p_fa | err 95 | v1 95 | v1s 95 | err 99 | v1 99 | v1s 99 |", "|---|---|---|---|---|---|---|"]
for fa in K.FAS:
    cells = []
    for lv in (95, 99):
        for mode in ("err", "v1", "v1s"):
            x = next(x for x in F if x["p_fa"] == fa and x["level"] == lv and x["reader"] == mode)
            cells.append(f"{x['mean_F1']:.2f} / {x['end_P']:.2f} ({x['groups']})")
    L.append(f"| {fa:.2f} | " + " | ".join(cells) + " |")
(VS.OUT / "v1s.md").write_text("\n".join(L) + "\n")
if "--chat" in sys.argv:
    for s in sets:
        for rd in NAMES:
            i = it(R, s, rd)
            fb = FB.own_fb(i)
            e = [FB.at(x["scores"], "end") for _, x in i]
            g = sum(z["groups"] for z in e)
            tl = sum(sum(1 for v in p["leaves"].values() if v >= 2) for p, _ in i)
            print(f"{s[:24]}|{rd}|{' '.join(f'{fb[q][2]:.2f}' if q in fb else '-' for q in FB.KO)}|{fb['end'][0]:.2f}/{fb['end'][1]:.2f}/{fb['end'][2]:.2f}|{fb['mean'][2]:.2f}|{g}:{tl}|{sum(z['unplaced'] for z in e) / len(e):.3f}|{cost(i).split(' /')[0]}|" + "|".join(cls(i)))
else:
    print("\n".join(L))
