#!/usr/bin/env python3
"""Report of v3eval.py. -> refine/v3/v3.md, sweep.csv ; --chat prints a compact summary"""
import csv
import json
import sys
from collections import defaultdict

import numpy as np

import cand as K
import errread3
import evwin_report as EVR
import fb_report as FB
import v3eval as VE

OUT = VE.OUT
R = [json.loads(x) for x in (OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
SETS = ["emulation", "emulation, held-out"] + list(EVR.SETS[1:])
allsets = {p["set"] for p in R}
sets = [s for s in SETS if s in allsets] + sorted(allsets - set(SETS))
names = [x["reader"] for x in R[0]["rows"] if not x["reader"].startswith("sweep")]
CL = (("< 10", 2, 9), ("10-49", 10, 49), ("50-199", 50, 199), (">= 200", 200, 10 ** 9))


def it(s, rd):
    return [(p, x) for p in R if p["set"] == s for x in p["rows"] if x["reader"] == rd]


def cost(i):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in i])
    return 1000 * c.mean(), 1000 * np.percentile(c, 90)


def sizecls(i):
    out = []
    for _, lo, hi in CL:
        vals, never = [], 0
        for p, x in i:
            for n, sz in p["leaves"].items():
                if lo <= sz <= hi:
                    f = x["first"].get(n)
                    (vals.append(f[1]) if f else None)
                    never += 0 if f else 1
        tot = len(vals) + never
        out.append(None if not tot else (np.median(vals) if vals else None, np.percentile(vals, 90) if vals else None, never, tot))
    return out


def cls_txt(c):
    if c is None:
        return "-"
    m, q, nv, tot = c
    return (f"{m:.0f} / {q:.0f}" if m is not None else "- / -") + f"; never {nv}/{tot}"


pm, pf = json.loads((K.OUT / "pairs.json").read_text())["GAP"]
L = ["# Reader variants v1 / v2 (user note 2026-11-24b; measurement only)\n", VE.__doc__.strip() + "\n", errread3.__doc__.strip() + "\n",
     f"GAP pair: p_miss {pm:.4f}, p_fa {pf:.4f}. Own-event rule 'now'.\n",
     "## 1. Grouping tables\n", "FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event mean / p90.\n"]
for s in sets:
    L += [f"### {s} ({len({p['run'] for p in R if p['set'] == s})} runs)\n",
          "| reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event |", "|---|---|---|---|---|---|---|"]
    for rd in names:
        i = it(s, rd)
        a, b = cost(i)
        L.append(f"| {rd} | {EVR.fb_row(i)} | {a:.0f} / {b:.0f} |")
    L.append("")
L += ["## 2. Own event at which a leaf is first separated, by leaf size (median / p90 over leaves separated; never separated / leaves)\n"]
for s in sets:
    L += [f"### {s}\n", "| reader | " + " | ".join(c[0] for c in CL) + " |", "|---|" + "---|" * len(CL)]
    for rd in names:
        L.append(f"| {rd} | " + " | ".join(cls_txt(c) for c in sizecls(it(s, rd))) + " |")
    L.append("")
F = []
for fa in K.FAS:
    for lv in (95, 99):
        for mode in ("err", "v1", "v2"):
            i = it("emulation, held-out", f"sweep {mode} fa{fa:.2f} {lv}")
            if i:
                fb = FB.own_fb(i)
                g = sum(FB.at(x["scores"], "end")["groups"] for _, x in i)
                F.append({"p_miss": round(pm, 4), "p_fa": fa, "level": lv, "reader": mode, "mean_F1": round(fb["mean"][2], 4),
                          "end_P": round(fb["end"][0], 4), "end_F1": round(fb["end"][2], 4), "groups": g})
with (OUT / "sweep.csv").open("w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(F[0]))
    w.writeheader()
    w.writerows(F)
L += ["## 3. Emulation held-out, false-alarm sweep (gap rule, p_miss GAP; v2 = K 16, unlimited, inherit). Cells mean F1 / end P (groups : 238)\n",
      "| p_fa | err 95 | v1 95 | v2 95 | err 99 | v1 99 | v2 99 |", "|---|---|---|---|---|---|---|"]
for fa in K.FAS:
    cells = []
    for lv in (95, 99):
        for mode in ("err", "v1", "v2"):
            x = next((x for x in F if x["p_fa"] == fa and x["level"] == lv and x["reader"] == mode), None)
            cells.append(f"{x['mean_F1']:.2f} / {x['end_P']:.2f} ({x['groups']})" if x else "-")
    L.append(f"| {fa:.2f} | " + " | ".join(cells) + " |")
L += ["", "## 4. v2 memory and time\n",
      "Per data set: max candidates held by one block (any event, any run); stored client ids over all blocks (mean over events "
      "and runs / max); clients cut by the repeat rule (sum); µs per event mean / p90 (err at the same level for comparison).\n",
      "| data set | reader | candidates per block max | stored ids mean / max | clients cut by repeat rule | µs per event | err µs |", "|---|---|---|---|---|---|---|"]
for s in sets:
    for rd in [n for n in names if n.startswith("v2")]:
        i = it(s, rd)
        e = it(s, "err " + rd.split()[-1])
        a, b = cost(i)
        c, d = cost(e)
        L.append(f"| {s} | {rd} | {max(x['mem_block_max'] for _, x in i)} | {np.mean([x['mem_ids_mean'] for _, x in i]):.1f} / "
                 f"{max(x['mem_ids_max'] for _, x in i)} | {sum(x['cand_cuts'] for _, x in i)} | {a:.0f} / {b:.0f} | {c:.0f} / {d:.0f} |")
(OUT / "v3.md").write_text("\n".join(L) + "\n")
if "--chat" in sys.argv:
    keep = ["hard", "err 95", "err 99", "v1 95", "v1 99"] + [n for n in names if n.startswith("v2")]
    for s in sets:
        print(f"### {s}")
        for rd in keep:
            i = it(s, rd)
            fb = FB.own_fb(i)
            e = [FB.at(x["scores"], "end") for _, x in i]
            g = sum(z["groups"] for z in e)
            tl = sum(sum(1 for v in p["leaves"].values() if v >= 2) for p, _ in i)
            up = sum(z["unplaced"] for z in e) / len(e)
            k = " ".join(f"{fb[q][2]:.2f}" if q in fb else "-" for q in FB.KO)
            print(f"{rd:32s} F1k {k} | end {fb['end'][0]:.2f}/{fb['end'][1]:.2f}/{fb['end'][2]:.2f} | mean {fb['mean'][2]:.2f} | {g}:{tl} | up {up:.3f} | "
                  + " | ".join(cls_txt(c) for c in sizecls(i)) + f" | µs {cost(i)[0]:.0f}")
else:
    print("\n".join(L))
