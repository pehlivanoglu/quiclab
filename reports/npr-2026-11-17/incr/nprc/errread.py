#!/usr/bin/env python3
"""Error-aware variant of the hard reader (user note 2026-11-23; measurement only, refine.Refine is not changed).

Per event and per block: n = members with an observed mark (1 or 0; NA members are not counted, FLAG), k = members
marked 1.
  - not cut if n - k <= U(n, p_miss)  (the unmarked members are explained by the detector's miss rate), or
    k <= U(n, p_fa)                   (the marked members are explained by the false-alarm rate);
    U(n, p) = upper binomial limit at the confidence level (scipy binom.ppf(level, n, p));
  - otherwise the block is cut as in refine.Refine (inside part, outside part, NA members wait with the two parts as
    candidates; unchanged pending logic).
A block that is not cut: majority side = 1 if k > n - k, 0 if k < n - k (FLAG: a tie counts no deviation and the
block is not hot); the block is hot for waiting clients when its majority is 1 (FLAG; refine.Refine: all observed
members inside).
Per client one counter: dev = events in which its mark differed from its block's majority while the block was not
cut; trials = events in which it was observed in its block while the block was not cut (whole events included);
expected deviation rate per trial = p_miss when the majority was 1, p_fa when it was 0; the client is cut from the
block when dev > U(trials, p_mean), p_mean = the mean of those per-trial rates (FLAG: binomial approximation of the
Poisson-binomial). Clients of one block cut in the same event with the same deviation history (the events of their
deviations) form one new block together. Counters restart at 0 for the cut clients and for every member of a block
that is cut (FLAG).
"""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache

from scipy.stats import binom

import refine as RF


class RefineErr(RF.Refine):
    def __init__(self, clients, p_miss, p_fa, level):
        super().__init__(clients)
        self.pm, self.pf, self.lv = p_miss, p_fa, level
        self.dev = defaultdict(int)
        self.trials = defaultdict(int)
        self.psum = defaultdict(float)
        self.hist = defaultdict(tuple)
        self.t = 0
        self.kept = 0            # events x blocks with both sides observed that were not cut
        self.dev_cuts = 0        # clients cut out by their deviation counter
        # observation counts in blocks not cut (no effect on this reader; used by errread2's own-rate estimate)
        self.n1 = self.d1 = self.n0 = self.d0 = 0

    @staticmethod
    @lru_cache(maxsize=None)
    def _U(n, p, lv):
        return int(binom.ppf(lv, n, p)) if n > 0 else 0

    def _reset(self, cs):
        for c in cs:
            self.dev.pop(c, None)
            self.trials.pop(c, None)
            self.psum.pop(c, None)
            self.hist.pop(c, None)

    def add(self, inside, outside, na):
        self.t += 1
        touched_in, touched_out, touched_na = defaultdict(set), defaultdict(set), defaultdict(set)
        for S, T in ((inside, touched_in), (outside, touched_out), (na, touched_na)):
            for c in S:
                b = self.of.get(c)
                if b is not None:
                    T[b].add(c)
        hot = set()
        for b in list(self.block):
            i, o = touched_in.get(b, set()), touched_out.get(b, set())
            if not i and not o:
                continue
            n, k = len(i) + len(o), len(i)
            cut = bool(i and o) and not (n - k <= self._U(n, self.pm, self.lv) or k <= self._U(n, self.pf, self.lv))
            if cut:
                self.cuts[b] += 1
                bi, bo = next(self._ids), next(self._ids)
                self.block[bi], self.block[bo] = set(i), set(o)
                self.whole[bi] = self.whole[bo] = 0
                self.cuts[bi] = self.cuts[bo] = 0
                for c in i:
                    self.of[c] = bi
                for c in o:
                    self.of[c] = bo
                for c in self.block[b] - i - o:
                    del self.of[c]
                    self.pending[c] = {bi, bo}
                self._reset(self.block[b])
                self.children[b] = (bi, bo)
                self._drop(b)
                hot.add(bi)
                continue
            self.whole[b] += 1
            if i and o:
                self.kept += 1
            if k > n - k:
                hot.add(b)
                maj, p, devs = 1, self.pm, o
            elif k < n - k:
                maj, p, devs = 0, self.pf, i
            else:
                continue
            for c in i | o:
                self.trials[c] += 1
                self.psum[c] += p
            if maj == 1:
                self.n1 += n
                self.d1 += len(devs)
            else:
                self.n0 += n
                self.d0 += len(devs)
            for c in devs:
                self.dev[c] += 1
                self.hist[c] = self.hist[c] + (self.t,)
            out = defaultdict(set)
            for c in devs:
                m = self.trials[c]
                if self.dev[c] > self._U(m, round(self.psum[c] / m, 6), self.lv):
                    out[self.hist[c]].add(c)
            if out:
                rest = set(self.block[b])
                parts = []
                for g in out.values():
                    rest -= g
                    parts.append(g)
                if rest:
                    parts.append(rest)
                ids = []
                for g in parts:
                    x = next(self._ids)
                    self.block[x] = set(g)
                    self.whole[x] = self.cuts[x] = 0
                    for c in g:
                        self.of[c] = x
                    ids.append(x)
                    self.dev_cuts += 0 if g is rest else len(g)
                for g in out.values():
                    self._reset(g)
                self.children[b] = tuple(ids)
                self._drop(b)
                if b in hot:
                    hot.discard(b)
                    hot.update(x for x, g in zip(ids, parts) if len(g & i) > len(g & o))
        for c in list(self.pending):
            if c in inside:
                keep_hot = True
            elif c in outside:
                keep_hot = False
            else:
                continue
            cand = self._resolve(self.pending[c])
            cand = {x for x in cand if (x in hot) == keep_hot}
            if not cand:
                self.contradictions += 1
                self.pending[c] = set(self.block)
            elif len(cand) == 1:
                x = cand.pop()
                self.block[x].add(c)
                self.of[c] = x
                del self.pending[c]
            else:
                self.pending[c] = cand
