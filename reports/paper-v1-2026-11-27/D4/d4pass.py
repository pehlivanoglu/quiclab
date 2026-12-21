#!/usr/bin/env python3
"""D4 Part 2-3: detector v3 alarm spans at the alarm levels n = 5 (G = 60) and n = 6 (G = 72), code scale G = 12 n.
B/bpass.py's worker unchanged (read only on run folders, folder state checked), one variant kind added here: 'G',
s3.run_cusum(df, shadow_v3.LABEL, G) with G given directly (no multiplier). The reference (G = 67.7) is B's v3-x1.

    d4pass.py rows [--jobs N]   546 step-B runs + 66 K6 non-gate runs       -> D4/rows.jsonl
    d4pass.py rowsrl [--jobs N] the 9 random-loss runs of the B4 microbenchmark list (weak spot)  -> D4/rows-rl.jsonl
    d4pass.py calm [--jobs N]   109 calm runs + 10 K6 gate calm runs         -> D4/calm.jsonl
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "B")]
import bpass as B  # noqa: E402

VAR = {"v3-n5": ("G", 60.0), "v3-n6": ("G", 72.0)}
_orig = B.run_variant


def run_variant(df, kind, val):
    if kind == "G":
        import shadow_v2_step3 as s3
        import shadow_v3 as V
        V.setup()
        return s3.run_cusum(df, V.LABEL, val, False)
    return _orig(df, kind, val)


B.run_variant = run_variant


def items():
    keep = []
    for rd, g in B.items():
        if rd.parent.name == B.K6.name or g:      # step-B rows carry GT-L; K6 non-gate runs
            keep.append((rd, g))
    return keep


def items_rl():
    return [(rd, g) for rd, g in B.items() if ("nloss" in rd.name or "neglossh" in rd.name) and not g]


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "rows":
        B.run_pass(HERE / "rows.jsonl", VAR, False, jobs, items())
    elif a[0] == "rowsrl":
        B.run_pass(HERE / "rows-rl.jsonl", VAR, False, jobs, items_rl())
    elif a[0] == "calm":
        B.run_calm(HERE / "calm.jsonl", VAR, jobs)
