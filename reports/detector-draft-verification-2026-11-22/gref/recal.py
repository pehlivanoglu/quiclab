#!/usr/bin/env python3
"""G_ref re-calibration on existing calm runs with the same rule (user 2026-11-22, verification item 3). Read-only on
the runs' existing frozen tick files (<run>/shadow-v2/ticks-frozen-owd/<sub>.csv); the detector is not changed.

Rule (scripts/shadow_v2_results.py:61-76, shadow_v2_step3.py:20-23): gmax = the largest G after arming over the calm
runs' flows in the fitting pass (g_ref None: no cap, statistics frozen from the running max); G_ref = the smallest
multiple m in GREF_MULT (1, 1.25, 1.5, 2, 3, 4, 6, 8, 12) of gmax at which the evaluator (theta_on 0.25, theta_off
0.125, T_clear) gives <= 0.1 false alarms per minute on those runs. Approximation (FLAG): every alarm start in a calm
run is a false alarm and every flow-minute after arming counts (the original counted against GT3 CLEAR time).
Detector settings as frozen OWD (floors, label "fuse d ... +hold gate:level+cap"). Pools: (A) calm s030 + s065 pfifo
r1 (closest to the original det-base calm030 / calm065 pfifo-r1); (B) every v3 C1a calm run with tick files.
"""
import sys
from pathlib import Path

import numpy as np

Q = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Q / "scripts"))
import shadow_v2_frozen as fr  # noqa: E402
import shadow_v2_step3 as s3  # noqa: E402
import shadow_v2_step5 as s5  # noqa: E402

fit = fr.FROZEN["OWD"]
s3.FLOORS.clear(); s3.FLOORS.update(fit["floors"])
s3.FIXED_STATS.clear(); s3.FIXED_STATS.update(fit["stats"])
LABEL = fr.LABEL["v2"] + " +hold gate:level+cap"
C = Q / ".runs" / "2026-11-14_1818_v3"


def flows(rd):
    return [s3.load_flow(f) for f in sorted((rd / "shadow-v2" / "ticks-frozen-owd").glob("*.csv")) if f.stem != "sub-ctrl"]


def calibrate(runs):
    F = [df for rd in runs for df in flows(rd)]
    fits = [s3.run_cusum(df, LABEL, None, False) for df in F]
    gmax = max(float(r["G"][r["armed"]:].max()) for r in fits if r["armed"] is not None)
    out = []
    for m in s3.GREF_MULT:
        n_fa, minutes = 0, 0.0
        for df in F:
            r = s3.run_cusum(df, LABEL, m * gmax, False)
            if r["armed"] is None:
                continue
            n_fa += len(s5.on_spans(r, s3.THETA_ON))
            minutes += (df.t.iloc[-1] - df.t.iloc[r["armed"]]) / 60
        out.append((m, m * gmax, n_fa, minutes, n_fa / minutes if minutes else float("nan")))
    chosen = next((x for x in out if x[4] <= 0.1), out[-1])
    return gmax, out, chosen, len(F)


def main():
    allc = sorted(p for p in C.glob("v3-C1a-calm-*") if (p / "shadow-v2" / "ticks-frozen-owd").is_dir())
    pools = {"A: calm s030 + s065, pfifo, r1": [p for p in allc if ("s030" in p.name or "s065" in p.name) and "pfifo-r1" in p.name],
             "B: every v3 C1a calm run": allc}
    L = ["# G_ref re-calibration on existing calm runs, same rule (2026-11-22)\n", __doc__.split("\n\n", 1)[1].strip() + "\n",
         f"Frozen G_ref (OWD, v2): {fit['g_ref']['v2']}.\n"]
    for name, runs in pools.items():
        gmax, out, ch, nf = calibrate(runs)
        L.append(f"## {name} ({len(runs)} runs, {nf} flows): {', '.join(p.name for p in runs)}\n")
        L.append(f"gmax = {gmax:.1f}. Chosen: m = {ch[0]} -> G_ref = {ch[1]:.1f} ({ch[4]:.3f} FA per flow-minute).\n")
        L.append("| m | G_ref = m x gmax | false alarms | flow-minutes | FA per flow-minute |")
        L.append("|---|---|---|---|---|")
        L += [f"| {m} | {g:.1f} | {n} | {mi:.1f} | {r:.3f} |" for m, g, n, mi, r in out]
        L.append("")
    (Path(__file__).resolve().parent / "recal.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
