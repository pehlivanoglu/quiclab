#!/usr/bin/env python3
"""Part 2 report, items 5 and 4 (from part2_events.py rows). -> refine/part2/item5.md, item4.md"""
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

import evwin_report as EVR
import part2_events as PE

OUT = PE.OUT
P = [json.loads(x) for x in (OUT / "events-rows.jsonl").read_text().splitlines() if x.strip()]
sets = [s for s in EVR.SETS if any(p["set"] == s for p in P)] + sorted({p["set"] for p in P} - set(EVR.SETS))

# item 5
L = ["# Item 5: planned events with no event, by reason (measured)\n", PE.__doc__.split("Item 4")[0].strip() + "\n",
     "| data set | W | planned | no event | share | of which joined | absorbed | silent | planned with an event but joined with another |",
     "|---|---|---|---|---|---|---|---|---|"]
for s in sets:
    for W in EVR.WS:
        a = Counter()
        for p in P:
            if p["set"] == s:
                a.update(p["why"][str(W)])
        if a["planned"]:
            L.append(f"| {s} | {EVR.wl(W)} | {a['planned']} | {a['none']} | {a['none'] / a['planned']:.3f} | {a['none_joined']} | "
                     f"{a['none_absorbed']} | {a['none_silent']} | {a['has_joined']} |")
(OUT / "item5.md").write_text("\n".join(L) + "\n")
print("\n".join(L))

# item 4
S = [x for p in P for x in p["spread"]]
L = ["\n# Item 4: alarm-start spread per (leaf, planned congestion), W 0.5 s onsets (measured)\n",
     "Spread = last - first of members' first alarm starts within [start - 0.5, end + 0.5] of the leaf's own windows; "
     "pairs with < 2 members alarming are counted, not used.\n",
     "| data set | queue | pairs used | < 2 alarming | p50 | p90 | p99 | max |", "|---|---|---|---|---|---|---|---|"]


def row(lab, q, xs):
    d = np.array([x["spread"] for x in xs if x["spread"] is not None])
    few = sum(1 for x in xs if x["spread"] is None)
    if len(d):
        L.append(f"| {lab} | {q} | {len(d)} | {few} | " + " | ".join(f"{np.percentile(d, v):.3f}" for v in (50, 90, 99)) + f" | {d.max():.3f} |")


for s in sets:
    xs = [x for p in P if p["set"] == s for x in p["spread"]]
    row(s, "all", xs)
    for q in sorted({x.get("aqm") or "?" for x in xs}):
        row(s, q, [x for x in xs if (x.get("aqm") or "?") == q])
E = [x for p in P if p["set"] == "emulation" for x in p["spread"] if x["spread"] is not None]
if E:
    thr = np.percentile([x["spread"] for x in E], 99)
    top = [x for x in E if x["spread"] >= thr]
    L += ["", f"## Emulation: the top 1 % (spread >= {thr:.3f} s, {len(top)} pairs) against all used pairs ({len(E)})\n"]
    for key in ("aqm", "block", "variant", "cell", "u", "d", "size"):
        ct, ca = Counter(str(x.get(key)) for x in top), Counter(str(x.get(key)) for x in E)
        L.append(f"- {key}: " + "; ".join(f"{k} {v} of {ca[k]} ({v / ca[k]:.1%})" for k, v in ct.most_common()))
    L += ["", "| run | leaf | size | alarming | start s | cell | u | d | spread s |", "|---|---|---|---|---|---|---|---|---|"]
    for x in sorted(top, key=lambda z: -z["spread"]):
        L.append(f"| {x['run']} | {x['leaf']} | {x['size']} | {x['alarming']} | {x['start']:.1f} | {x.get('cell')} | {x.get('u')} | {x.get('d')} | {x['spread']:.3f} |")
(OUT / "item4.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
