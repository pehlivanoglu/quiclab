#!/usr/bin/env python3
"""Grouping v2 (fixed by the user 2026-11-27, C10; GROUPING-V2.md). The one entry point that produces the v2 output.

    grouping_v2.py pickle <event-list.pkl> [--out F.jsonl]
    grouping_v2.py run <run folder> [--det v3|frozen] [--det-dir D] [--out F.jsonl]

Setting (do not change without the user):
  1. Splitting: reader R1 = C/readers.Reader mode "v1", p_miss = p_fa = TOL = 0.05, level LV = 0.95.
  2. Merge layer after every closed event (reporting only; the reader's partition is never changed): C7/c7.Merge,
     variant "a" (a pair's counts start when the two blocks were split from each other); a block is marked in an event
     when k > n - k (k marked of n judged members); score Jaccard nAB / (nA + nB - nAB) with its one-sided 95 %
     Clopper-Pearson lower bound (c7.LB = beta.ppf(0.05, nAB, nA + nB - nAB - nAB + 1)); blocks with score >= LEVEL = 0.5
     are one group; chaining = connected components (c7.components); no warm-up rule.
  3. A reported group none of whose clients was marked so far (the never-marked remainder) is "not yet grouped": its
     clients are reported outside every group.
Output per event: the reported groups (client sets; a set of one client is a client outside) and the placed clients.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "C7"), str(HERE / "C")]
import c7  # noqa: E402
import readers as RD  # noqa: E402

NAME = "grouping v2"
READER_MODE = "v1"
TOL = 0.05
LV = 0.95
VAR = "a"
SCORE = "jac"
LEVEL = 0.5
FALLBACK = ("min", 0.7)      # the fallback setting of C10 Part 1 (used only if the pass rule fails)


class GroupingV2:
    def __init__(self, clients, score=SCORE, level=LEVEL):
        self.clients = list(clients)
        self.R = RD.Reader(clients, TOL, TOL, LV, mode=READER_MODE)
        self.M = c7.Merge(self.R, VAR)
        self.si = c7.SYMS.index(score)
        self.level = level
        self.marked = set()
        self.t_split = self.t_merge = 0.0

    def add(self, inside, outside, na):
        """one closed event -> (reported groups [set], placed clients set)"""
        t = time.perf_counter()
        self.R.add(inside, outside, na)
        t1 = time.perf_counter()
        self.marked |= inside
        self.M.update(self.R, inside, outside)
        S = self.M.scores(self.R)
        live = [b for b, g in self.R.block.items() if g]
        comps = c7.components(live, [p for p, sc in S.items() if sc[self.si] >= self.level])
        groups = [set().union(*[self.R.block[b] for b in comp]) for comp in comps]
        gone = set().union(*[g for g in groups if not (g & self.marked)]) if groups else set()
        groups = [g for g in groups if g & self.marked]
        self.t_split += t1 - t
        self.t_merge += time.perf_counter() - t1
        return groups, set(self.R.of) - gone


def read_marks(clients, marks, score=SCORE, level=LEVEL):
    G = GroupingV2(clients, score, level)
    return [G.add(*m) for m in marks], G


def read_pickle(pkl, score=SCORE, level=LEVEL):
    import pickle
    d = pickle.loads(Path(pkl).read_bytes())
    return read_marks(d["clients"], d["marks"], score, level)


def build_run(run_dir, det="v3", det_dir=None):
    """the event list of one run with the existing builders (emulation: C/cbuild = corr.emu_build with detector v3;
    simulation: corr.sim_build from the detector folder), pickle in the builders' cache outside quiclab."""
    import cbuild
    X = cbuild.patch()
    rd = Path(run_dir)
    if (rd / "v3-stimuli.csv").exists():          # emulation run
        assert det == "v3", "emulation runs are read with detector v3"
        rows = X.emu_build((str(rd), "emulation", rd.name))
    else:
        rows = X.sim_build(rd, det_dir, det)
    return next(r for r in rows if r["cfg"] == "a")["cache"]


if __name__ == "__main__":
    a = sys.argv[1:]
    out = Path(a[a.index("--out") + 1]) if "--out" in a else None
    if a[0] == "pickle":
        pkl = a[1]
    else:
        det = a[a.index("--det") + 1] if "--det" in a else "v3"
        pkl = build_run(a[1], det, a[a.index("--det-dir") + 1] if "--det-dir" in a else None)
    res, G = read_pickle(pkl)
    fh = out.open("w") if out else sys.stdout
    for i, (groups, placed) in enumerate(res):
        big = [g for g in groups if len(g) >= 2]
        inside = set().union(*big) if big else set()
        fh.write(json.dumps({"event": i, "groups": [sorted(g) for g in big],
                             "outside": sorted(set(G.clients) - inside)}) + "\n")
