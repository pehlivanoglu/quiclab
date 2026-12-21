#!/usr/bin/env python3
"""Grouping v2 with sparse storage of the merge counts ("S", adopted by the user 2026-12-01): the entry point for
grouping from now on. Same method, setting and output as grouping_v2.py (the frozen reference, not edited); only the
merge layer's storage differs.

    grouping_v2s.py pickle <event-list.pkl> [--out F.jsonl]
    grouping_v2s.py run <run folder> [--det v3|frozen] [--det-dir D] [--out F.jsonl]

Storage (C7/c7.Merge stores a record for every pair of live blocks, B (B - 1) / 2):
  - only pairs marked together at least once (n_AB > 0) are stored;
  - a pair's record [n_AB, base] is created when the two blocks are first marked together; base is the count the
    frozen code gives both blocks at the split where their lines of descent separated (the last common ancestor's
    count when its children were created), read from the line of descent;
  - at a split the children copy only the parent's stored records (the frozen code also copies the pairs without a
    count, and creates every sibling pair).
Scores (Jaccard, one-sided 95 % Clopper-Pearson lower bound, level 0.5), connected components, rule 3 and the reader
are the frozen code's. Every score uses (n_AB, n_A, n_B), which are the frozen values, so the output is the frozen
output; R/s_check.py checks this after every event on the recorded event lists.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
import grouping_v2 as V2  # noqa: E402  (frozen reference; also puts C7 / C on the path)
import c7  # noqa: E402

NAME = "grouping v2 (sparse storage)"


class MergeS(c7.Merge):
    def __init__(self, R, var):
        assert var == "a"
        super().__init__(R, var)
        self.par = {}            # block -> the block it was split from
        self.split_c = {}        # split block -> its count when its children were created

    def sync(self, R):
        for b, xs in list(R.children.items()):
            if b in self.seen_children:
                continue
            self.seen_children.add(b)
            cp = self.c.pop(b, 0)
            self.split_c[b] = cp
            old = self.adj.pop(b, {})
            for x in xs:
                self.c[x] = cp
                self.adj.setdefault(x, {})
                self.par[x] = b
            for X, rec in old.items():          # stored records all have n_AB > 0
                self.adj[X].pop(b, None)
                self.nz.discard((min(b, X), max(b, X)))
                for x in xs:
                    r2 = list(rec)
                    self.adj[x][X] = self.adj[X][x] = r2
                    self.nz.add((min(x, X), max(x, X)))

    def _base(self, x, y):
        anc, u = set(), x
        while u in self.par:
            u = self.par[u]
            anc.add(u)
        v = y
        while v not in anc:
            v = self.par[v]
        return self.split_c[v]

    def update(self, R, inside, outside):
        self.sync(R)
        live = [b for b, g in R.block.items() if g]
        marked = []
        for b in live:
            g = R.block[b]
            k = len(g & inside)
            n = k + len(g & outside)
            if n and k > n - k:
                marked.append(b)
        for b in marked:
            self.c[b] += 1
        for i, x in enumerate(marked):
            for y in marked[i + 1:]:
                rec = self.adj[x].get(y)
                if rec is None:
                    rec = [0, self._base(x, y)]
                    self.adj[x][y] = self.adj[y][x] = rec
                rec[0] += 1
                self.nz.add((min(x, y), max(x, y)))
        npairs = sum(len(v) for v in self.adj.values()) // 2
        self.max_pairs = max(self.max_pairs, npairs)
        return marked


class GroupingV2S(V2.GroupingV2):
    """GroupingV2 (frozen reader, setting, add()) with the sparse merge storage"""
    def __init__(self, clients, score=V2.SCORE, level=V2.LEVEL):
        super().__init__(clients, score, level)
        self.M = MergeS(self.R, V2.VAR)


def read_marks(clients, marks, score=V2.SCORE, level=V2.LEVEL):
    G = GroupingV2S(clients, score, level)
    return [G.add(*m) for m in marks], G


def read_pickle(pkl, score=V2.SCORE, level=V2.LEVEL):
    import pickle
    d = pickle.loads(Path(pkl).read_bytes())
    return read_marks(d["clients"], d["marks"], score, level)


build_run = V2.build_run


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
