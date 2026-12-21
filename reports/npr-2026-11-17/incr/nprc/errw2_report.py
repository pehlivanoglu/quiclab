#!/usr/bin/env python3
"""Report of errw2.py next to hard b and the truth-based error-rate reader (errw.py). -> refine/errw2/errw2.md
--chat prints a compact form (F1 per k instead of P/R/F1)."""
import json
import re
import sys
from collections import defaultdict

import numpy as np

import errw
import errw2
import evwin_report as EVR

A = [json.loads(x) for x in (errw2.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
B = [json.loads(x) for x in (errw.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
by = defaultdict(list)
for p in A:
    by[(p["set"], p["W"])].append(("x", p))
for p in B:
    if p["W"] in errw2.WS:
        by[(p["set"], p["W"])].append(("t", p))
ORDER = ["hard", "err95", "err99", "fix0.5-95", "fix0.5-99", "fix1-95", "fix1-99", "fix2-95", "fix2-99", "online-95", "online-99"]
LABEL = {"hard": "hard b", "err95": "truth rates 95", "err99": "truth rates 99"}
sets = [s for s in EVR.SETS if any(k[0] == s for k in by)] + sorted({k[0] for k in by} - set(EVR.SETS))
pm, pf = errw2.base_pair()


def cost(it):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in it])
    return f"{1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f}"


L = ["# Truth-free error-rate readers, b marks (user note 2026-11-23b; measurement only)\n", errw2.__doc__.strip() + "\n",
     __import__("errread2").__doc__.strip() + "\n",
     f"Fixed pair x1 = p_miss {pm:.4f}, p_fa {pf:.4f}; x0.5 = {pm / 2:.4f}, {pf / 2:.4f}; x2 = {2 * pm:.4f}, {2 * pf:.4f}.\n",
     "Columns: FlowBot P/R/F1 at k 1 / 2 / 3 / 5 / 7 / 10 own events | end | mean | groups : true leaves | not placed | "
     "µs per event (reader add; mean / p90). 'truth rates' = errw.py (rates pooled per data set and window with the truth).\n"]
for s in sets:
    L += [f"### {s} ({len([1 for t, _ in by[(s, 0.5)] if t == 'x'])} runs)\n",
          "| W | reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event |",
          "|---|---|---|---|---|---|---|---|"]
    for W in errw2.WS:
        for rd in ORDER:
            src = "t" if rd.startswith("err") else "x"
            it = [(p, x) for t, p in by[(s, W)] if t == src for x in p["rows"] if x["reader"] == rd]
            if it:
                L.append(f"| {EVR.wl(W)} | {LABEL.get(rd, rd)} | {EVR.fb_row(it)} | {cost(it)} |")
    on = [(W, x["reader"], x["rates_end"]) for W in errw2.WS for t, p in by[(s, W)] if t == "x" for x in p["rows"]
          if x["reader"].startswith("online")]
    if on:
        agg = defaultdict(list)
        for W, r, v in on:
            if v:
                agg[(W, r)].append(v)
        L.append("\nOnline rates at the end of the run (mean over runs, p_miss / p_fa): " + "; ".join(
            f"{EVR.wl(W)} {r}: {np.mean([v[0] for v in a]):.4f} / {np.mean([v[1] for v in a]):.4f}" for (W, r), a in sorted(agg.items())))
    L.append("")
(errw2.OUT / "errw2.md").write_text("\n".join(L) + "\n")
if "--chat" in sys.argv:
    for x in L:
        if x.startswith("| W"):
            print("| W | reader | F1 k1 2 3 5 7 10 | end P/R/F1 | mean F1 | groups:leaves | not placed | µs/event |")
        elif x.startswith("|---"):
            print("|---|---|---|---|---|---|---|---|")
        elif x.startswith("| "):
            c = [y.strip() for y in x.strip("|").split("|")]
            ks = re.split(r" / (?=[0-9-])", c[2])
            f1 = " ".join(k.split("/")[-1] if k.count("/") == 2 else "-" for k in ks)
            print(f"| {c[0].replace(' (FROZEN)', ' **F**')} | {c[1]} | {f1} | {c[3]} | {c[4].split('/')[-1] if c[4].count('/') == 2 else c[4]} | {c[5]} | {c[6]} | {c[7]} |")
        elif x.startswith("###") or x.startswith("\nOnline") or x.startswith("Fixed"):
            print(x)
else:
    print("\n".join(L))
