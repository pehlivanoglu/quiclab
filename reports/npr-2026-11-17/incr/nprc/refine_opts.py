#!/usr/bin/env python3
"""Options for clients that are NA at a cut in the hard reader (user 2026-11-23 item 2; measurements only, the user
decides). refine.Refine is not changed; these are subclasses.

  a  RefineKeep: a client that is NA at a cut stays with the part that holds the majority of its block's observed
     members (FLAG: ties -> the inside part) and is marked provisional, with the other part as its alternative. At its
     next own mark (1 or 0): if the mark agrees with its part's majority side in that event it becomes final; if it
     goes against it, the client is moved to the alternative (the alternative's current sub-part on the client's side
     in that event; FLAG: the largest such, else the largest sub-part) and becomes final. A provisional client that
     is NA again at a later cut of its part follows the same rule again.
  b  RefineVote(n): as the reference, but a waiting client keeps vote counts only for the two parts of the cut that
     left it waiting and their later sub-parts: per candidate, agreements = events in which the client's mark equals
     the candidate's side (hot = at least one observed member inside and at least half of its observed members inside;
     FLAG). After n of its own marks (n = 2, 3, 5) it joins the candidate it agrees with most (FLAG ties: the larger
     block). No elimination, no reset to all blocks.
  c  refine.Refine (reference): elimination over the two parts; a contradiction resets the candidates to all blocks.
"""
from __future__ import annotations

from collections import defaultdict

import refine as RF


def _sides(R, inside, outside):
    """per live block: (n inside, n outside) among its placed observed members this event."""
    n_in, n_out = defaultdict(int), defaultdict(int)
    for c in inside:
        b = R.of.get(c)
        if b is not None:
            n_in[b] += 1
    for c in outside:
        b = R.of.get(c)
        if b is not None:
            n_out[b] += 1
    return n_in, n_out


class RefineKeep(RF.Refine):
    def __init__(self, clients):
        super().__init__(clients)
        self.prov = {}                       # client -> alternative block id (resolved through children)

    def add(self, inside, outside, na):
        # 1) provisional clients with a mark: confirm or move (before this event's cuts)
        n_in, n_out = _sides(self, inside, outside)
        for c in list(self.prov):
            if c not in inside and c not in outside:
                continue
            b = self.of.get(c)
            if b is None:
                self.prov.pop(c)
                continue
            mi, mo = n_in[b] - (c in inside), n_out[b] - (c in outside)   # the others in its block
            alt = self.prov.pop(c)
            if mi + mo == 0 or (mi >= mo) == (c in inside):
                continue                      # agrees with its part (or nobody else observed): final
            cands = [x for x in self._resolve({alt}) if x in self.block and x != b]
            if not cands:
                continue
            want = [x for x in cands if (n_in[x] > 0 and n_in[x] >= n_out[x]) == (c in inside)]
            dst = max(want or cands, key=lambda x: len(self.block[x]))
            self.block[b].discard(c)
            if not self.block[b]:
                self._drop(b)
            self.block[dst].add(c)
            self.of[c] = dst
        # 2) cuts as the reference, but NA members stay with the majority part, provisional
        before = set(self.block)
        na_in_block = defaultdict(set)
        for c in na:
            b = self.of.get(c)
            if b is not None:
                na_in_block[b].add(c)
        super().add(inside, outside, na)
        for b, cs in na_in_block.items():
            if b in before and b not in self.block and b in self.children:      # b was cut in this event
                bi, bo = self.children[b]
                ni, no = len(self.block.get(bi, ())), len(self.block.get(bo, ()))
                keep, other = (bi, bo) if ni >= no else (bo, bi)
                for c in cs:
                    if c in self.pending:
                        del self.pending[c]
                        self.block[keep].add(c)
                        self.of[c] = keep
                        self.prov[c] = other


class RefineVote(RF.Refine):
    def __init__(self, clients, n_marks):
        super().__init__(clients)
        self.n_marks = n_marks
        self.votes = {}                       # client -> [marks seen, {block id: agreements}]

    def add(self, inside, outside, na):
        n_in, n_out = _sides(self, inside, outside)
        hot = {b for b in self.block if n_in[b] > 0 and n_in[b] >= n_out[b]}
        # votes of waiting clients (before this event's cuts); they do not cut and are not eliminated
        waiting = dict(self.pending)
        for c, cand in waiting.items():
            if c not in inside and c not in outside:
                continue
            v = self.votes.setdefault(c, [0, {}])
            cur = self._resolve(cand)
            self.pending[c] = cur
            v[0] += 1
            for x in cur:
                v[1][x] = v[1].get(x, 0) + ((x in hot) == (c in inside))
        # run the reference cut logic without its elimination for already-waiting clients
        self.pending = {}
        super().add(inside, outside, na)
        new_wait = self.pending
        self.pending = {}
        par = self._parent
        for c, cand in waiting.items():
            if c in self.of:
                continue
            cur = self._resolve(cand)
            v = self.votes.get(c, [0, {}])
            # a split candidate hands its count to its parts
            ag = {}
            for x in cur:
                src = x
                while src not in v[1] and src in par:
                    src = par[src]
                ag[x] = v[1].get(src, 0)
            v[1] = {**v[1], **ag}
            if v[0] >= self.n_marks and cur:
                dst = max(cur, key=lambda x: (ag.get(x, 0), len(self.block.get(x, ()))))
                self.block[dst].add(c)
                self.of[c] = dst
                self.votes.pop(c, None)
            else:
                self.pending[c] = cur
        for c, cand in new_wait.items():
            self.pending[c] = cand
            self.votes[c] = [0, {}]

    @property
    def _parent(self):
        p = {}
        for b, kids in self.children.items():
            for k in kids:
                p[k] = b
        return p
