#!/usr/bin/env python3
"""Part 1 tables (user note 2026-11-23): per data set and event window, side by side: hard reader b, hard reader c2-D3
(evwin.py rows) and the error-rate reader b at 95 % / 99 % (errw.py rows); own-event rule 'now' (errw has only 'now'),
plus hard b / c2 with the 0.5 s tolerance rule. µs per event = reader add time (mean / p90). Also checks that errw's
hard b equals evwin's hard b. -> refine/part1.md"""
import json
from collections import defaultdict

import numpy as np

import evwin_report as EVR
import errw

E = EVR.load()
R = [json.loads(x) for x in (errw.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
ev, er = defaultdict(list), defaultdict(list)
for p in E:
    ev[(p["set"], p["W"])].append(p)
for p in R:
    er[(p["set"], p["W"])].append(p)
order = [s for s in EVR.SETS if any(k[0] == s for k in ev)] + sorted({k[0] for k in ev} - set(EVR.SETS))


def cost(it):
    c = np.concatenate([np.array(x["cost_ms"]) for _, x in it])
    return f"{1000 * c.mean():.0f} / {1000 * np.percentile(c, 90):.0f}"


L, bad = [], 0
for s in order:
    n = len(ev[(s, 0.5)])
    for rule in ("now", "tol"):
        L += [f"### {s} ({n} runs), own-event rule '{rule}'\n",
              "| W | reader, marks | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | µs per event mean / p90 |",
              "|---|---|---|---|---|---|---|---|"]
        for W in EVR.WS:
            for ver in ("b", "c2-D3"):
                it = EVR.items_of(ev[(s, W)], rule, ver)
                if it:
                    L.append(f"| {EVR.wl(W)} | hard, {ver} | {EVR.fb_row(it)} | {cost(it)} |")
            if rule == "now":
                for rd in ("err95", "err99"):
                    it = [(p, x) for p in er[(s, W)] for x in p["rows"] if x["reader"] == rd]
                    if it:
                        L.append(f"| {EVR.wl(W)} | {rd}, b | {EVR.fb_row(it)} | {cost(it)} |")
                a = EVR.fb_row(EVR.items_of(ev[(s, W)], "now", "b"))
                b = EVR.fb_row([(p, x) for p in er[(s, W)] for x in p["rows"] if x["reader"] == "hard"])
                bad += a != b
        L.append("")
L.insert(0, __doc__.split("->")[0].strip() + "\n\nCheck errw hard b == evwin hard b (all sets, windows): "
         + ("equal" if not bad else f"{bad} cells differ") + "\n")
(EVR.OUT.parent / "part1.md").write_text("\n".join(L) + "\n")
import re, sys
if "--chat" in sys.argv:
    for x in L:
        if x.startswith("| ") and "/" in x and not x.startswith("| W"):
            c = [y.strip() for y in x.strip("|").split("|")]
            f1 = " ".join(t.split("/")[2] for t in c[2].split(" / ") if t.count("/") == 2) if c[2].count("/") >= 2 else c[2]
            ks = [t for t in re.split(r" / (?=[0-9-])", c[2])]
            f1 = " ".join(k.split("/")[-1] if k.count("/") == 2 else "-" for k in ks)
            print(f"| {c[0].replace(' (FROZEN)', ' **FROZEN**')} | {c[1]} | {f1} | {c[3]} | {c[4].split('/')[-1] if c[4].count('/') == 2 else c[4]} | {c[5]} | {c[6]} | {c[7]} |")
        elif x.startswith("| W"):
            print("| W | reader | F1 k 1 2 3 5 7 10 | end P/R/F1 | mean F1 | groups : leaves | not placed | µs/event mean / p90 |")
        elif x.startswith("|---"):
            print("|---|---|---|---|---|---|---|---|")
        elif x.startswith("###"):
            print(x)
else:
    print("\n".join(L))
