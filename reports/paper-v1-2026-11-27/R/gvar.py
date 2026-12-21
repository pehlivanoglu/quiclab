#!/usr/bin/env python3
"""Variants of the merge step of grouping v2 (task 2026-11-30, 'Two ways to lower the cost of the merge step').
New file; the frozen code (C7/c7.py, C/readers.py, grouping_v2.py) is not edited and stays the reference.

  S    MergeS: sparse storage. Only pairs with n_AB > 0 are stored. A pair's record is created when the two blocks
       are first marked together; its base (the count the frozen code gives both blocks at the split where their
       lines of descent separated) is read from the line of descent: base = the last common ancestor's count when
       its children were created. At a split the children copy only the parent's stored (n_AB > 0) records; sibling
       pairs are not created. Scores, components, rule 3 and the reader as frozen. Same output as frozen by
       construction (checked per event).
  M-a  MergeM(mode "a"): after the frozen count update of an event, every connected component of the pairs with
       score >= the frozen level (Jaccard, one-sided 95 % Clopper-Pearson lower bound, 0.5) is joined into one block
       of the reader's partition; repeated until no pair reaches the level. The joined block J starts fresh: its count
       0 and every pair (J, C) starts at n_AB = 0 with C's current count as C's base.
  M-b  MergeM(mode "b"): as M-a, but J takes, for each other block C, the record of the part P of J with the most
       joint events with C (largest n_PC; ties: the part with the lower block id): n_JC = n_PC, n_J = n_P, n_C as in
       P's record.
  M (both): J is an ordinary block for the reader (block counters whole / cuts = 0 as for a new block; per-client
       counters kept); a later cut splits it as any block, its parts start as at a frozen split. A joined part gets J
       as its only child (R.children[part] = (J,)), so the pending rule's candidate resolution maps it to J. Rule 3
       unchanged. Records carry one base per block, [n_AB, base_lo, base_hi] (lo / hi = the lower / higher block
       id): a joined block's count differs from the other block's, which the frozen single base cannot express. With
       joins off the records hold the frozen values (checked: same output as frozen).
Counters for the report: joins, join-then-split cycles (a joined block later split by the reader).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1)]
import grouping_v2 as V2  # noqa: E402  (also puts C7 / C on the path)
import c7  # noqa: E402

JAC = c7.SYMS.index(V2.SCORE)


from grouping_v2s import MergeS  # noqa: E402  (S: the adopted entry point, one copy of the code)


class MergeM(c7.Merge):
    def __init__(self, R, var, mode="a", join=True):
        assert var == "a" and mode in ("a", "b")
        super().__init__(R, var)
        self.mode, self.do_join = mode, join
        self.joined, self.joins, self.cycles = set(), 0, 0

    def sync(self, R):
        for b, xs in list(R.children.items()):
            if b in self.seen_children:
                continue
            self.seen_children.add(b)
            if b in self.joined:
                self.cycles += 1
            cp = self.c.pop(b, 0)
            old = self.adj.pop(b, {})
            for x in xs:
                self.c[x] = cp
                self.adj.setdefault(x, {})
            for X, rec in old.items():
                self.adj[X].pop(b, None)
                self.nz.discard((min(b, X), max(b, X)))
                bb, bX = (rec[1], rec[2]) if b < X else (rec[2], rec[1])
                for x in xs:
                    r2 = [rec[0], bX, bb] if X < x else [rec[0], bb, bX]
                    self.adj[x][X] = self.adj[X][x] = r2
                    if r2[0] > 0:
                        self.nz.add((min(x, X), max(x, X)))
            for i, x in enumerate(xs):
                for y in xs[i + 1:]:
                    rec = [0, cp, cp]
                    self.adj[x][y] = self.adj[y][x] = rec

    def scores(self, R):
        out = {}
        for x, y in self.nz:
            if not R.block.get(x) or not R.block.get(y):
                continue
            nab, bx, by = self.adj[x][y]
            na, nb = self.c[x] - bx, self.c[y] - by
            out[(x, y)] = (min(c7.LB(nab, na), c7.LB(nab, nb)), c7.LB(nab, na + nb - nab), nab, na, nb)
        return out

    def update(self, R, inside, outside):
        marked = super().update(R, inside, outside)      # frozen count update (calls self.sync)
        if self.do_join:
            while True:
                S = self.scores(R)
                live = [b for b, g in R.block.items() if g]
                comps = [cc for cc in c7.components(live, [p for p, sc in S.items() if sc[JAC] >= V2.LEVEL]) if len(cc) >= 2]
                if not comps:
                    break
                for cc in comps:
                    self._join(R, sorted(cc))
        return marked

    def _rec(self, x, y):
        return self.adj[x][y]

    def _n_own(self, P, C, rec):
        """P's count relative to the record (P, C)"""
        return self.c[P] - (rec[1] if P < C else rec[2])

    def _join(self, R, comp):
        J = next(R._ids)
        members = set().union(*[R.block[b] for b in comp])
        cs = set(comp)
        others = [C for C in self.adj if C not in cs]
        new = {}
        for C in others:
            if self.mode == "a":
                new[C] = [0, self.c[C], 0]                       # C < J: [n_AB, base_C, base_J]; c[J] = 0
            else:
                best = None
                for P in comp:
                    rec = self.adj[P].get(C)
                    if rec is None:
                        continue
                    if best is None or rec[0] > best[1][0]:
                        best = (P, rec)
                if best is None:
                    new[C] = [0, self.c[C], 0]
                else:
                    P, rec = best
                    bC = rec[1] if C < P else rec[2]
                    new[C] = [rec[0], bC, -self._n_own(P, C, rec)]   # n_J = 0 - base_J = n_P
        for b in comp:
            for X in self.adj.pop(b, {}):
                if X in self.adj:
                    self.adj[X].pop(b, None)
                self.nz.discard((min(b, X), max(b, X)))
            self.c.pop(b, None)
            R.children[b] = (J,)
            self.seen_children.add(b)
            R._drop(b)
        R.block[J] = members
        R.whole[J] = R.cuts[J] = 0
        for c in members:
            R.of[c] = J
        self.c[J] = 0
        self.adj[J] = {}
        for C, rec in new.items():
            self.adj[J][C] = self.adj[C][J] = rec
            if rec[0] > 0:
                self.nz.add((C, J))
        self.joined.add(J)
        self.joins += 1


def merge_factory(kind, join=True):
    return {"frozen": c7.Merge, "S": MergeS,
            "Ma": lambda R, v: MergeM(R, v, "a", join), "Mb": lambda R, v: MergeM(R, v, "b", join)}[kind]


class GV(V2.GroupingV2):
    """GroupingV2 with the merge step of variant `kind` (frozen / S / Ma / Mb); add() is GroupingV2.add"""
    def __init__(self, clients, kind, join=True):
        super().__init__(clients)
        self.kind = kind
        self.M = merge_factory(kind, join)(self.R, V2.VAR)


def patch_c7(kind):
    """in this process: c7._read (the rows pipeline) builds the variant's merge step"""
    c7.Merge = merge_factory(kind)
