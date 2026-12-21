#!/usr/bin/env python3
"""Addition E (user 2026-11-21): GT-L misses with no alarm at all (miss class iii) in the cells where they concentrate
(fq_codel, K3 L8 hytb, cake): per cell a few worked episodes, what the queue and the detector's signals looked like.
Read-only; the frozen detector is replayed on its own tick files (farm outside quiclab, deleted).

    e_worked.py [--per-run 2] [--runs 3]   -> e-worked.md

Episode choice (fixed, not by outcome): per cell the first --runs runs (sorted by name) that have class-iii misses, and
in each the first --per-run class-iii episodes in time. Class iii = no alarm start in [t_on - 1 s, t_end] and no alarm
on at t_on (the 2 s rule's split, stepb_report.flow_score).
Per episode: GT-L episode, overlapping forward GT-Q episodes of the client (resource, max sojourn), the router's median
sojourn at the client's leaf egress in [t_on - 1, t_end + 1] (100 ms bins, max), and from the frozen replay inside
[t_on, t_end]: F1 max (ms, queue delay as the detector sees it), G max / alarm-on level (THETA_ON x 2 G_ref), share of
masked and of no-data ticks, positive tick sums of F1 / F2 / F3 / loss.
Cause, only where the numbers show one: "masked" (>= half the episode masked), "no data" (>= half no-data ticks),
"G below the on level" with F1 max below the GT-L enter level (10 ms) = the detector's queue delay never reached the
truth's level; otherwise "not explained". These labels are descriptive (P), not a rule.
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "reports" / "k5-contrib-2026-11-19"))
sys.path.insert(0, str(ROOT / "reports"))
import k5_contrib as K  # noqa: E402
import stepb_report as S  # noqa: E402
from runpath import run_dir  # noqa: E402

FARM = Path("/home/ubuntu/a5-farm-tmp/eworked")
CELLS = {"fq_codel": lambda r: r["aqm"] == "fq_codel", "K3 L8 hytb": lambda r: r["block"] == "L8" and "hytb" in r["run"],
         "cake": lambda r: r["aqm"] == "cake"}


def class3(f, sp):
    st = sorted(a for a, b in sp if a >= S.WARM)
    out = []
    for a, b in f["gtl"]:
        if a < S.WARM:
            continue
        lo = a - S.PRE
        if any(lo <= x <= b for x in st):
            continue
        if any(x < lo and y >= a for x, y in sp):
            continue
        out.append((a, b))
    return out


def replay(rd):
    import det_eval as d
    import r2
    import shadow_v2_frozen as fz
    import shadow_v2_step3 as s3
    fd = K.farm(rd, FARM)
    r2._setup()
    run = d.Run(fd)
    out = {}
    for s, df in r2.flows(run).items():
        r = s3.run_cusum(df, r2.FROZEN_LABEL, fz.FROZEN["OWD"]["g_ref"]["v2"], False)
        out[s] = (df, r)
    return out, 2 * s3.THETA_ON * fz.FROZEN["OWD"]["g_ref"]["v2"], fd


def main(argv):
    per = int(argv[argv.index("--per-run") + 1]) if "--per-run" in argv else 2
    nrun = int(argv[argv.index("--runs") + 1]) if "--runs" in argv else 3
    pick = {c: [] for c in CELLS}
    with (HERE / "stepb" / "rows.jsonl").open() as fh:
        for line in fh:
            r = json.loads(line)
            if "error" in r:
                continue
            for c, ok in CELLS.items():
                if ok(r):
                    eps = {s: class3(f, [tuple(x) for x in f["spans"]]) for s, f in r["flows"].items()}
                    n = sum(len(v) for v in eps.values())
                    if n:
                        pick[c].append((r["run"], r, eps, n))
    L = ["# Addition E: GT-L misses with no alarm (class iii), worked episodes (2026-11-21; frozen detector)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n"]
    before_all = {}
    for c in CELLS:
        runs = sorted(pick[c], key=lambda z: z[0])
        tot = sum(z[3] for z in runs)
        L.append(f"## {c}\n\nRuns with class-iii misses: {len(runs)}; class-iii episodes: {tot}.\n")
        L.append("| run | client | GT-L episode s | GT-Q episodes overlapping (resource, max sojourn ms) | leaf egress "
                 "sojourn max ms | F1 max ms | G max / on level | masked / no data | positive sums F1 / F2 / F3 / loss | "
                 "cause |")
        L.append("|---" * 10 + "|")
        for name, r, eps, n in runs[:nrun]:
            rd = run_dir(r["campaign"], name)
            before_all[name] = K.folder_state(rd)
            rep, g_on, fd = replay(rd)
            soj = r.get("sojourn") or {}
            k = 0
            for s in sorted(eps):
                for a, b in eps[s]:
                    if k >= per:
                        break
                    k += 1
                    f = r["flows"][s]
                    gq = [(e.get("resource", "?"), e.get("max_sojourn_ms")) for e in f["gtq"]
                          if e["dir"] == "forward" and e["t0"] <= b and e["t1"] >= a]
                    hop = min((h for h, v in soj.items() if s in v["clients"]), key=lambda h: len(soj[h]["clients"]),
                              default=None)
                    sj = "-"
                    if hop:
                        m = [x for x in soj[hop]["median_ms"][max(0, int((a - 1) / 0.1)):int((b + 1) / 0.1) + 1]
                             if x is not None]
                        sj = f"{max(m):.1f}" if m else "-"
                    df, rr = rep[s]
                    t = df.t.to_numpy()
                    i0, i1 = np.searchsorted(t, [a, b])
                    i1 = max(i1, i0 + 1)
                    F1 = df.F1.to_numpy()[i0:i1]
                    G = np.asarray(rr["G"])[i0:i1]
                    msk = float(df.masked.to_numpy()[i0:i1].mean())
                    nod = float(df.no_data.to_numpy()[i0:i1].mean())
                    pos = [float(np.clip(np.nan_to_num(np.asarray(rr["s_f"][x])[i0:i1]), 0, None).sum())
                           for x in ("F1", "F2", "F3", "L")]
                    f1m = float(np.nanmax(F1)) if np.isfinite(F1).any() else math.nan
                    gm = float(G.max()) if len(G) else math.nan
                    if msk >= 0.5:
                        cause = "masked"
                    elif nod >= 0.5:
                        cause = "no data"
                    elif gm < g_on and (not math.isfinite(f1m) or f1m < 10.0):
                        cause = "G below the on level; detector queue delay below 10 ms"
                    else:
                        cause = "not explained"
                    L.append(f"| {name} | {s} | {a:.2f}-{b:.2f} ({b - a:.2f}) | "
                             + ("; ".join(f"{x[0]} {x[1]}" for x in gq) if gq else "none") + f" | {sj} | "
                             f"{f1m:.1f} | {gm:.1f} / {g_on:.1f} | {msk:.2f} / {nod:.2f} | "
                             + " / ".join(f"{x:.2f}" for x in pos) + f" | {cause} |")
            if K.folder_state(rd) != before_all[name]:
                raise RuntimeError(f"run folder changed: {rd}")
            if fd.is_dir() and fd.resolve().is_relative_to(FARM):
                shutil.rmtree(fd)
        L.append("")
    (HERE / "e-worked.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
