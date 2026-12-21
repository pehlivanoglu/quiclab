#!/usr/bin/env python3
"""Two variants of the error-rate reader (user note 2026-11-24b; measurement only; errread.RefineErr is not changed).

Same rule as errread.RefineErr (block test per event, majority, per-client deviation counter, pending clients) except:

v1 (one-sided tolerance): a block with marked and unmarked observed members is NOT cut only when
   n - k <= U(n, p_miss) (nearly all marked, the unmarked explained by misses); otherwise it is cut as in the hard
   reader. The false-alarm side has no tolerance.

v1s (user note 2026-11-24c): v1 plus: a block with exactly one marked observed member (k = 1) is NOT cut; the
   block's majority is then 0 (k < n - k; n = 2 is a tie, no deviation counted, FLAG), so the marked client's
   deviation counter rises with the expected rate p_fa per trial (FLAG: the reader's false-alarm rate, the same GAP
   p_fa as the error-rate reader); it is cut out when dev > U(trials, p_mean) as in RefineErr. Two or more marked
   clients with unmarked ones are cut as in the hard reader, unless the miss side holds.

v2 (repeat rule): both sides of the tolerance as RefineErr, plus memory on the false-alarm side.
   - FA-side keep = the block has marked and unmarked observed members, is not cut, k <= U(n, p_fa) and k < n - k.
   - In an FA-side keep the marked members (i) are compared with each remembered candidate C of the block, C taken
     as C & current members (FLAG); |C| < 2 skipped. Overlap = i & C. If |overlap| >= 2 and |overlap| > U(|C|, p_fa,
     level) (same rate and level as the reader), the overlap is cut from the block as one new block, the rest stays
     as another new block (ids as the deviation cut). FLAG: at most one candidate cut per block per event, the
     candidate with the largest overlap; the triggering candidate is dropped; the deviation counter is not updated
     for that block in that event; counters of the cut clients restart at 0.
   - Otherwise, if |i| >= 2, i is stored as a new candidate of the block.
   - Settings (FLAG, two values each): K = candidates kept per block (oldest dropped) 4 / 16; age = candidates
     expire after this many reader events since stored, 30 / unlimited; on any cut of a block (hard-side cut,
     deviation cut, candidate cut) its candidates are dropped ('drop') or passed to each new block restricted to
     its members ('inherit', |C & members| >= 2).
   Memory: candidates and stored client ids per block are counted after every event.
"""
from collections import defaultdict

import errread as ER


class RefineV(ER.RefineErr):
    def __init__(self, clients, p_miss, p_fa, level, mode="v2", K=16, age=None, inherit=True):
        super().__init__(clients, p_miss, p_fa, level)
        self.mode, self.K, self.age, self.inherit = mode, K, age, inherit
        self.cand = defaultdict(list)            # block id -> [(frozenset clients, t stored)]
        self.cand_cuts = 0                       # clients cut out by the repeat rule
        self.mem_block_max = 0                   # most candidates held by one block (any event)
        self.mem_ids_max = 0                     # most client ids stored over all blocks (any event)
        self.mem_ids_sum = 0
        self.mem_events = 0

    def _pass(self, b, children):
        cs = self.cand.pop(b, [])
        if not (self.inherit and cs):
            return
        for x in children:
            m = self.block.get(x, set())
            lst = [(frozenset(C & m), t) for C, t in cs if len(C & m) >= 2]
            if lst:
                self.cand[x] = (self.cand.get(x, []) + lst)[-self.K:]

    def _new_blocks(self, b, parts):
        ids = []
        for g in parts:
            x = next(self._ids)
            self.block[x] = set(g)
            self.whole[x] = self.cuts[x] = 0
            for c in g:
                self.of[c] = x
            ids.append(x)
        self.children[b] = tuple(ids)
        self._pass(b, ids)
        self._drop(b)
        return ids

    def add(self, inside, outside, na):
        self.t += 1
        touched_in, touched_out = defaultdict(set), defaultdict(set)
        for S, T in ((inside, touched_in), (outside, touched_out)):
            for c in S:
                b = self.of.get(c)
                if b is not None:
                    T[b].add(c)
        hot = set()
        for b in list(self.block):
            if b not in self.block:
                continue
            i, o = touched_in.get(b, set()), touched_out.get(b, set())
            if not i and not o:
                continue
            n, k = len(i) + len(o), len(i)
            miss_ok = n - k <= self._U(n, self.pm, self.lv)
            fa_ok = k <= self._U(n, self.pf, self.lv)
            tol = miss_ok if self.mode == "v1" else (miss_ok or k == 1) if self.mode == "v1s" else (miss_ok or fa_ok)
            if i and o and not tol:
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
                self._pass(b, (bi, bo))
                self._drop(b)
                hot.add(bi)
                continue
            if self.mode == "v2" and i and o and fa_ok and k < n - k:
                mem = self.block[b]
                cs = [(C, t) for C, t in self.cand.get(b, []) if self.age is None or self.t - t <= self.age]
                best = None
                for j, (C, t) in enumerate(cs):
                    Cm = C & mem
                    if len(Cm) < 2:
                        continue
                    ov = i & Cm
                    if len(ov) >= 2 and len(ov) > self._U(len(Cm), self.pf, self.lv) and (best is None or len(ov) > len(best[1])):
                        best = (j, ov)
                if best is not None:
                    j, ov = best
                    del cs[j]
                    self.cand[b] = cs
                    rest = mem - ov
                    ids = self._new_blocks(b, [ov] + ([rest] if rest else []))
                    self._reset(ov)
                    self.cand_cuts += len(ov)
                    hot.add(ids[0])
                    continue
                if len(i) >= 2:
                    cs.append((frozenset(i), self.t))
                self.cand[b] = cs[-self.K:]
            self.whole[b] += 1
            if i and o:
                self.kept += 1
            if k > n - k:
                hot.add(b)
                p, devs = self.pm, o
            elif k < n - k:
                p, devs = self.pf, i
            else:
                continue
            for c in i | o:
                self.trials[c] += 1
                self.psum[c] += p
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
                was_hot = b in hot
                ids = self._new_blocks(b, parts)
                self.dev_cuts += sum(len(g) for g in out.values())
                for g in out.values():
                    self._reset(g)
                if was_hot:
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
        for b in [b for b in self.cand if b not in self.block]:
            del self.cand[b]
        if self.mode == "v2":
            ids = sum(len(C) for cs in self.cand.values() for C, _ in cs)
            self.mem_ids_max = max(self.mem_ids_max, ids)
            self.mem_block_max = max([self.mem_block_max] + [len(cs) for cs in self.cand.values()])
            self.mem_ids_sum += ids
            self.mem_events += 1
