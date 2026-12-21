"""D4 v3 Part 1: corrected GT-L (no change to scripts/gt3.py).

Rule (user, D4 v3 Part 1a): a chain of consecutive episodes of one client that share an onset counts as one episode,
from the first onset to the last end. Same onset is the code's mark of 'the delay channel never left its stay level'
(gt3.py: the next active frame keeps the same `since`, T1c-gtl-chains.md section 2), so the two conditions of the
note select the same chains here.
Labels: a later part of a chain starts at the same onset, so its span already covers the earlier part; the union of
the spans (in-episode mask, calm cells) does not change, only the episode list. fix_flow checks this.
"""
from __future__ import annotations

import numpy as np

EPS = 1e-9


def merge(eps):
    """[(onset, end), ...] of one flow -> (merged list, number of input episodes absorbed into a previous one)."""
    out, absorbed = [], 0
    for a, b in sorted((float(a), float(b)) for a, b in eps):
        if out and abs(a - out[-1][0]) <= EPS:
            out[-1][1] = max(out[-1][1], b)
            absorbed += 1
        else:
            out.append([a, b])
    return [(a, b) for a, b in out], absorbed


def fix_flow(f, S):
    """Corrected episode list on one prepared step-B flow dict (stepb_report.prep done). Returns absorbed count."""
    new, absorbed = merge(f["gtl"])
    n = len(f["_inep"])
    inep = np.zeros(n, bool)
    for a, b in new:
        if a >= S.WARM:
            inep[int(a / S.GRID):int(b / S.GRID) + 1] = True
    assert (inep == f["_inep"]).all(), "in-episode mask changed by the merge"
    f["gtl_old"], f["gtl"] = list(f["gtl"]), new
    return absorbed
