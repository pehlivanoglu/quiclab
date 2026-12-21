#!/usr/bin/env python3
"""Item 7 (user note 2026-11-23): hard reader cost per event against the number of marked clients. Code fact: refine.Refine.add
loops over inside, outside and na (every present client: outside = all observed 0s) and over every current block, so the
work per event grows with present clients + blocks, not with marked (1) clients only. Measured: errw.py read rows (hard,
b marks, W 0.5 s, own add time per event) joined with the cached marks (same events, same order).
Cost numbers are wall time under shared load (other jobs running), single measurement per event. -> refine/part2/item7.md"""
import json
import pickle
from collections import defaultdict
from pathlib import Path

import numpy as np

import errw
import evwin_report as EVR

OUT = Path(__file__).resolve().parent / "refine" / "part2"
R = [json.loads(x) for x in (errw.OUT / "read-rows.jsonl").read_text().splitlines() if x.strip()]
M = {(json.loads(x)["run"], json.loads(x)["W"]): json.loads(x)["cache"] for x in (errw.OUT / "rates-rows.jsonl").read_text().splitlines() if x.strip()}
acc = defaultdict(list)
for p in R:
    if p["W"] != 0.5:
        continue
    d = pickle.loads(Path(M[(p["run"], 0.5)]).read_bytes())
    c = next(x for x in p["rows"] if x["reader"] == "hard")["cost_ms"]
    for (ins, out, na), t in zip(d["marks"], c):
        acc[p["set"]].append((len(ins), len(ins) + len(out) + len(na), 1000 * t))
L = [__doc__.split("->")[0].strip() + "\n"]
L += ["| data set | events | clients per event (present) p50 | marked per event p50 / p90 / max | µs per event mean / p50 / p90 | "
      "corr(µs, marked) | corr(µs, present) | slope µs per marked client | slope µs per present client |",
      "|---|---|---|---|---|---|---|---|---|"]
bins = []
for s in [s for s in EVR.SETS if s in acc] + sorted(set(acc) - set(EVR.SETS)):
    a = np.array(acc[s])
    k, n, t = a[:, 0], a[:, 1], a[:, 2]
    ck = np.corrcoef(t, k)[0, 1] if k.std() else float("nan")
    cn = np.corrcoef(t, n)[0, 1] if n.std() else float("nan")
    sk = np.polyfit(k, t, 1)[0] if k.std() else float("nan")
    sn = np.polyfit(n, t, 1)[0] if n.std() else float("nan")
    L.append(f"| {s} | {len(a)} | {np.median(n):.0f} | {np.median(k):.0f} / {np.percentile(k, 90):.0f} / {k.max():.0f} | "
             f"{t.mean():.1f} / {np.median(t):.1f} / {np.percentile(t, 90):.1f} | {ck:.2f} | {cn:.2f} | {sk:.3f} | {sn:.3f} |")
    q = np.unique(np.percentile(k, [0, 25, 50, 75, 90, 100]))
    for lo, hi in zip(q[:-1], q[1:]):
        sel = (k >= lo) & (k <= hi)
        bins.append(f"| {s} | {lo:.0f}-{hi:.0f} | {sel.sum()} | {np.median(t[sel]):.1f} | {np.median(n[sel]):.0f} |")
L += ["", "## µs per event by marked-client band\n", "| data set | marked clients | events | µs p50 | present clients p50 |", "|---|---|---|---|---|"] + bins
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "item7.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
