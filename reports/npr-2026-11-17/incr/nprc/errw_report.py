#!/usr/bin/env python3
"""Report of errw.py (error-aware hard reader, b marks, every window). -> refine/errw/errw.md"""
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

import errread
import errw
import evwin_report as EVR

OUT = errw.OUT
READERS = ("hard", "err95", "err99")


def main():
    P = [json.loads(x) for x in (OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
    rates = {(x["set"], x["W"]): x for x in json.loads((OUT / "rates.json").read_text())}
    by = defaultdict(lambda: defaultdict(list))
    for p in P:
        by[p["set"]][p["W"]].append(p)
    order = [s for s in EVR.SETS if s in by] + sorted(s for s in by if s not in EVR.SETS)
    L = ["# Error-aware hard reader, b marks, by event window (user note 2026-11-23; measurement only)\n",
         errread.__doc__.strip() + "\n", errw.__doc__.strip() + "\n",
         "Data sets: " + "; ".join(f"{s}: {len(by[s][0.5])} runs" for s in order) + ".\n",
         "## Detector error rates measured on the data (b marks, per event)\n",
         "| data set | W | member marks observed | misses | p_miss | non-member marks observed | false alarms | p_fa |",
         "|---|---|---|---|---|---|---|---|"]
    for s in order:
        for W in EVR.WS:
            r = rates.get((s, W))
            if r:
                L.append(f"| {s} | {EVR.wl(W)} | {r['mem_obs']} | {r['miss']} | {r['p_miss']:.4f} | {r['non_obs']} | {r['fa']} | {r['p_fa']:.4f} |")
    L.append("")
    L += ["## Grouping tables\n",
          "FlowBot P/R/F1 by own events k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | ms per "
          "event (reader add; mean / p90) | blocks kept by the error rule (block-events with both sides observed, not cut) "
          "| clients cut out by their counter.\n"]
    for s in order:
        L += [f"### {s}\n", "| W | reader | FlowBot P/R/F1, k 1 / 2 / 3 / 5 / 7 / 10 | end | mean | groups : true leaves | not placed | ms per event | kept | cut by counter |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for W in EVR.WS:
            ps = by[s].get(W, [])
            for rd in READERS:
                it = [(p, x) for p in ps for x in p["rows"] if x["reader"] == rd]
                if not it:
                    continue
                c = np.concatenate([np.array(x["cost_ms"]) for _, x in it]) if it else np.zeros(1)
                kept = sum(x.get("kept", 0) for _, x in it) if rd != "hard" else "-"
                dc = sum(x.get("dev_cuts", 0) for _, x in it) if rd != "hard" else "-"
                L.append(f"| {EVR.wl(W)} | {rd} | {EVR.fb_row(it)} | {c.mean():.2f} / {np.percentile(c, 90):.2f} | {kept} | {dc} |")
        L.append("")
    L += ["## Leaves under 10 clients: own event at which first separated\n",
          "First separated = the first event after which one reported block equals the leaf's members (gscore.Track "
          "'first'); value = the leaf's own events up to then (event number in brackets); 'never' = not by the end.\n"]
    for s in order:
        rows = []
        for W in EVR.WS:
            for p in by[s].get(W, []):
                R = {x["reader"]: x for x in p["rows"]}
                for n, sz in sorted(p["leaves"].items()):
                    if 2 <= sz < 10:
                        cells = []
                        for rd in READERS:
                            f = R[rd]["first"].get(n)
                            cells.append(f"{f[1]} ({f[0]})" if f else "never")
                        rows.append(f"| {EVR.wl(W)} | {p['run']} | {n} | {sz} | {p['own_total'].get(n, 0)} | " + " | ".join(cells) + " |")
        if rows:
            L += [f"### {s}\n", "| W | run | leaf | size | own events | hard | err95 | err99 |", "|---|---|---|---|---|---|---|---|"] + rows + [""]
            for W in EVR.WS:
                sub = [x for x in rows if x.startswith(f"| {EVR.wl(W)} |")]
                if sub:
                    cnt = [sum(1 for x in sub if x.split("|")[6 + j].strip() != "never") for j in range(3)]
                    L.append(f"- {EVR.wl(W)}: small leaves {len(sub)}; separated by the end: hard {cnt[0]}, err95 {cnt[1]}, err99 {cnt[2]}")
            L.append("")
    (OUT / "errw.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
