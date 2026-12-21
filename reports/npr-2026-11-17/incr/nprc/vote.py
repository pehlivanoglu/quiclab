#!/usr/bin/env python3
"""Voted refinement reader (user 2026-11-22 correction: one event = one vote, nothing permanent). Separate file; the
hard reader (refine.py) and the frozen readers are not changed.

Chosen implementation (cheapest found that follows the principle): mechanism (i) for every cut, mechanism (ii) only for
clients that the hard bookkeeping cannot place (NA at a cut, joining clients).

Bookkeeping (hard, as refine.py): blocks are cut by every event that has observed members of a block on both sides;
a cut block becomes a node of a cut tree with its two parts as children (parts are cut again later -> a tree).
  (i) per cut node two counts since the cut: 'apart' (events in which one part was hot and the other not) and
      'together' (events in which both parts were hot). A part is hot in an event if at least half of its observed
      (non-NA) members are inside (FLAG: majority, ties hot). The cut event itself counts as the first 'apart' vote
      (FLAG). Only nodes above an inside or NA client are visited: cost per event = (inside + NA clients) x depth of
      the cut tree; no pass over past events, no client pairs.
  Report at level (s, m): a cut is kept (the parts reported apart) when apart >= m and apart / (apart + together)
      >= s; otherwise its two parts are reported as one group (the largest live block under each part is joined;
      FLAG: when a part has kept cuts inside it, the other part joins that part's largest block). A part that
      behaves with the block again lowers the share and is counted back in: nothing is permanent.
  (ii) a client that is NA at a cut, and a joining client, is not placed in the bookkeeping; it keeps vote counts
      against every block instead of hard elimination: n1 / n0 = events it was marked 1 / 0, and per block that was
      hot while it was marked, h1 / h0 = such events with the client 1 / 0. Agreement with block X = h1[X] + (n0 -
      h0[X]) (a block never hot while it was marked agrees n0 times). It is reported in the block it agrees with
      most (best block per reported group) when n1 + n0 >= m and that group is unique and agrees more than a never-hot block (n0); else not placed.
      Only hot blocks are visited (cost = pending clients x hot blocks); a split block hands its counts to both
      parts (FLAG). Pending clients do not cut blocks and do not vote in (i).
State: per client its block (or its vote counts while pending), per block / node its size, parent, children and the
two counts.
"""
from __future__ import annotations

from collections import defaultdict
from itertools import count


class Voted:
    def __init__(self, clients):
        self._ids = count()
        b = next(self._ids)
        self.block = {b: set(clients)}       # live leaf block -> placed clients
        self.of = {c: b for c in clients}
        self.parent = {}                     # node -> cut node above it
        self.kids = {}                       # cut node -> (part a, part b)
        self.size = {b: len(clients)}        # node -> placed clients under it
        self.apart, self.together = {}, {}
        self.pend = {}                       # client -> [n1, n0, {block: [h1, h0]}]
        self.watch = defaultdict(set)        # block -> pending clients with counts for it

    # ------------------------------------------------------------------------------------------------ helpers
    def _bump(self, node, d):
        while node is not None:
            self.size[node] = self.size.get(node, 0) + d
            node = self.parent.get(node)

    def join(self, c):
        self.pend[c] = [0, 0, {}]

    def leave(self, c):
        b = self.of.pop(c, None)
        if b is not None:
            self.block[b].discard(c)
            self._bump(b, -1)
            if not self.block[b]:
                del self.block[b]
        p = self.pend.pop(c, None)
        if p:
            for x in p[2]:
                self.watch[x].discard(c)

    # ------------------------------------------------------------------------------------------------ one event
    def add(self, inside, outside, na):
        ins_b, out_b, na_b = defaultdict(set), defaultdict(set), defaultdict(set)
        for c in inside:
            b = self.of.get(c)
            if b is not None:
                ins_b[b].add(c)
        for c in outside:
            b = self.of.get(c)
            if b is not None:
                out_b[b].add(c)
        for c in na:
            b = self.of.get(c)
            if b is not None:
                na_b[b].add(c)
        # (i) votes on existing cuts: inside / NA counts per node, by walking up from touched blocks
        ins_n, na_n = defaultdict(int), defaultdict(int)
        for src, dst in ((ins_b, ins_n), (na_b, na_n)):
            for b, s in src.items():
                node, k = b, len(s)
                while node is not None:
                    dst[node] += k
                    node = self.parent.get(node)

        def hot(node):
            i = ins_n.get(node, 0)
            return i > 0 and 2 * i >= self.size.get(node, 0) - na_n.get(node, 0)
        for node in ins_n:
            if node in self.kids:
                a, b = self.kids[node]
                ha, hb = hot(a), hot(b)
                if ha != hb:
                    self.apart[node] += 1
                elif ha:
                    self.together[node] += 1
        hot_blocks = {b for b in ins_b if hot(b)}
        # (ii) pending clients vote against hot blocks (before this event's cuts)
        for c, p in self.pend.items():
            if c in inside:
                p[0] += 1
                k = 0
            elif c in outside:
                p[1] += 1
                k = 1
            else:
                continue
            for x in hot_blocks:
                e = p[2].get(x)
                if e is None:
                    e = p[2][x] = [0, 0]
                    self.watch[x].add(c)
                e[k] += 1
        # hard cuts (bookkeeping)
        for b in list(ins_b):
            i, o = ins_b[b], out_b.get(b)
            if not (i and o):
                continue
            bi, bo = next(self._ids), next(self._ids)
            mem = self.block.pop(b)
            self.block[bi], self.block[bo] = set(i), set(o)
            for c in i:
                self.of[c] = bi
            for c in o:
                self.of[c] = bo
            rest = mem - i - o
            for c in rest:                   # NA (or unobserved) members: not placed, vote instead
                del self.of[c]
                self.pend[c] = [0, 0, {}]
            self.kids[b] = (bi, bo)
            self.parent[bi] = self.parent[bo] = b
            self.size[bi], self.size[bo] = len(i), len(o)
            if rest:
                self._bump(b, -len(rest))
            self.apart[b], self.together[b] = 1, 0
            for c in self.watch.pop(b, ()):  # a split block hands its counts to both parts
                p = self.pend.get(c)
                if p and b in p[2]:
                    e = p[2].pop(b)
                    p[2][bi], p[2][bo] = list(e), list(e)
                    self.watch[bi].add(c)
                    self.watch[bo].add(c)

    # ------------------------------------------------------------------------------------------------ report
    def report(self, s, m):
        """Groups at level (share apart s, minimum votes m): list of frozensets (all sizes) and the placed set."""
        par = {}

        def find(x):
            while par.get(x, x) != x:
                par[x] = par.get(par[x], par[x])
                x = par[x]
            return x
        # largest live block under each node (bottom-up over the cut tree)
        big = {}

        def largest(node):
            if node in big:
                return big[node]
            if node in self.block:
                r = (len(self.block[node]), node)
            elif node in self.kids:
                r = max((largest(k) for k in self.kids[node]), default=(0, None))
            else:
                r = (0, None)
            big[node] = r
            return r
        stack = list(self.kids)
        import sys
        sys.setrecursionlimit(max(10000, 4 * len(self.kids) + 100))
        for node in stack:
            a, b = self.kids[node]
            ap, tg = self.apart[node], self.together[node]
            if ap >= m and ap / (ap + tg) >= s:
                continue
            ra, rb = largest(a)[1], largest(b)[1]
            if ra is not None and rb is not None:
                x, y = find(ra), find(rb)
                if x != y:
                    par[x] = y
        groups = defaultdict(set)
        for b, mem in self.block.items():
            if mem:
                groups[find(b)] |= mem
        placed = set(self.of)
        for c, (n1, n0, ent) in self.pend.items():
            if n1 + n0 < m or not ent:
                continue
            best = {}
            for x, e in ent.items():
                if x in self.block:
                    g = find(x)
                    best[g] = max(best.get(g, -1), e[0] + n0 - e[1])
            ag = sorted(((v, g) for g, v in best.items()), reverse=True)
            if not ag or ag[0][0] <= n0 or (len(ag) > 1 and ag[1][0] == ag[0][0]):
                continue
            groups[ag[0][1]].add(c)
            placed.add(c)
        return [frozenset(g) for g in groups.values() if g], placed
