"""C2 readers (note 2026-11-27 12:00): R1 = v1, R3 = v1s, R2 = v1 + a counter for clients marked alone.

The v1 / v1s paths are errread3.RefineV's (mode "v1" / "v1s"), copied unchanged except that every cut is logged
(event index, kind, the clients cut out, block size n, marked k). Checked against errread3.RefineV: identical
blocks after every event (tests in test_readers.py).

R2 (mode "r2"), as the note states, with these choices where it leaves a detail open (each the simplest option
that mirrors v1's miss-side counter):
  - "Alone" event of a block: exactly one judged (observed) member marked and at least two judged members unmarked
    (k = 1, n >= 3, i.e. k < n - k). With n = 2 a single mark is a tie (k = n - k): v1 handles it on its miss side and
    no counter moves, as v1 does for ties.
  - An alone event does NOT split the block. The marked client's a += 1.
  - e (per client) += 1 in every event in which the client is judged in a block that is not split (including ties,
    all-marked and all-unmarked events); the same events in which v1 counts a trial, plus ties.
  - Cut when a > U(e, p_miss, level), U = the upper 95 % quantile of Bin(e, 0.05): the miss side's function and
    values (no new constant). The client is cut out of its block as a block of its own; its counters (e, a and v1's)
    restart at 0, as v1's deviation cut restarts the cut clients' counters.
  - In an alone event v1's own counter is updated as in an all-unmarked event (trials for every judged member, no
    deviation): the alone mark is counted once, by the new counter.
  - Everything else (miss-side tolerance, hard cut of the false-alarm side when k >= 2, deviation counter, pending
    clients) is v1's.
"""
from __future__ import annotations

from collections import defaultdict
import sys
from pathlib import Path

NPRC = Path(__file__).resolve().parents[2] / "npr-2026-11-17" / "incr" / "nprc"
sys.path.insert(0, str(NPRC))
import errread as ER  # noqa: E402


def final_of(R, b):
    """C6: the final blocks a (possibly split) block id stands for (its descendants still present)."""
    out, stack = set(), [b]
    while stack:
        x = stack.pop()
        if x in R.block and R.block[x]:
            out.add(x)
        stack.extend(R.children.get(x, ()))
    return out


class Reader(ER.RefineErr):
    def __init__(self, clients, p_miss, p_fa, level, mode="v1"):
        super().__init__(clients, p_miss, p_fa, level)
        assert mode in ("v1", "v1s", "r2")
        self.mode = mode
        self.e = defaultdict(int)
        self.a = defaultdict(int)
        self.cutlog = []          # (event index, kind, frozenset clients cut out, n, k, extra)
        self.alone_marks = []     # (event index, client) for every alone event (r2 / v1s / v1 alike: k = 1 < n - k)
        self.covered = []         # C6 side output: per event, the block ids covered (kept whole with the marked side)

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
        self._drop(b)
        return ids

    def _reset_all(self, cs):
        self._reset(cs)
        for c in cs:
            self.e.pop(c, None)
            self.a.pop(c, None)

    def add(self, inside, outside, na):
        self.t += 1
        self._event(inside, outside, self.t)

    def _event(self, inside, outside, ev):
        """one event: every touched block (_block), then the pending clients"""
        touched_in, touched_out = defaultdict(set), defaultdict(set)
        for S, T in ((inside, touched_in), (outside, touched_out)):
            for c in S:
                b = self.of.get(c)
                if b is not None:
                    T[b].add(c)
        hot = set()
        cov = set()
        self.covered.append(cov)
        for b in list(self.block):
            if b not in self.block:
                continue
            i, o = touched_in.get(b, set()), touched_out.get(b, set())
            if not i and not o:
                continue
            self._block(b, i, o, ev, hot, cov)
        self._pending(inside, outside, hot)

    def _hard(self, b, i, o, n, k, ev, hot, extra=None):
        """hard cut of block b: marked side / unmarked side; its unjudged members become pending"""
        parts_log = {"o": frozenset(o), "rest": frozenset(self.block[b] - i - o), **(extra or {})}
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
        self._reset_all(self.block[b])
        self.children[b] = (bi, bo)
        self._drop(b)
        hot.add(bi)
        self.cutlog.append((ev, "hard", frozenset(i), n, k, parts_log))

    def _block(self, b, i, o, ev, hot, cov):
        """one block judged in event ev: i = its marked members, o = its unmarked judged members"""
        n, k = len(i) + len(o), len(i)
        alone = k == 1 and k < n - k
        if alone:
            self.alone_marks.append((ev, next(iter(i))))
        miss_ok = n - k <= self._U(n, self.pm, self.lv)
        tol = miss_ok if self.mode == "v1" else (miss_ok or k == 1) if self.mode == "v1s" else (miss_ok or alone)
        if i and o and not tol:
            self._hard(b, i, o, n, k, ev, hot)
            return
        self.whole[b] += 1
        if i and o:
            self.kept += 1
        if i and (k > n - k or not o):   # C6: kept whole with its marked side (the side the tolerance test keeps)
            cov.add(b)
        if self.mode == "r2":
            for c in i | o:
                self.e[c] += 1
            if alone:
                c0 = next(iter(i))
                self.a[c0] += 1
                if self.a[c0] > self._U(self.e[c0], self.pm, self.lv):
                    info = (self.e[c0], self.a[c0], self._U(self.e[c0], self.pm, self.lv))
                    rest = self.block[b] - {c0}
                    self.restlog = getattr(self, "restlog", {})
                    self.restlog[len(self.cutlog)] = frozenset(rest)
                    for c in i | o:
                        self.trials[c] += 1
                        self.psum[c] += self.pf
                    self._new_blocks(b, [{c0}] + ([rest] if rest else []))
                    self._reset_all({c0})
                    self.dev_cuts += 1
                    self.cutlog.append((ev, "alone", frozenset({c0}), n, k, info))
                    return
                for c in i | o:        # alone event: v1's counter as for an all-unmarked event
                    self.trials[c] += 1
                    self.psum[c] += self.pf
                return
        if k > n - k:
            hot.add(b)
            p, devs, side = self.pm, o, "dev-miss"
        elif k < n - k:
            p, devs, side = self.pf, i, "dev-fa"
        else:
            return
        for c in i | o:
            self.trials[c] += 1
            self.psum[c] += p
        for c in devs:
            self.dev[c] += 1
            self.hist[c] = self.hist[c] + (ev,)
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
            block_before = frozenset(self.block[b])
            ids = self._new_blocks(b, parts)
            self.dev_cuts += sum(len(g) for g in out.values())
            for g in out.values():
                self._reset_all(g)
                self.cutlog.append((ev, side, frozenset(g), n, k,
                                    {"rest": block_before - g, "marked_side_cut": bool(g & i)}))
            if was_hot:
                hot.discard(b)
                hot.update(x for x, g in zip(ids, parts) if len(g & i) > len(g & o))

    def _pending(self, inside, outside, hot):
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
