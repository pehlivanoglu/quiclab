#!/usr/bin/env python3
"""Refinement reader (user 2026-11-22; a bottom-up reader proposed by the user). Separate file; the frozen readers
are not changed.

Reader
  - All present clients start in one block. For each event, every block that the event cuts (it has observed members
    inside and observed members outside) is split into its inside part and its outside part. Per block two counts:
    events in which it stayed whole (all its observed members on one side; FLAG: a block with no observed member in
    the event is not counted) and events that cut it. New blocks start with both counts at 0.
  - Output at any time: the blocks with at least two placed clients; a block's confidence is its count of whole
    events. No pass over past events.
  - NA at a cut: a client of a cut block that is NA in that event is not placed on either side. It waits as "not
    placed" with the two halves as its candidates (a candidate that later splits is replaced by its parts) and is
    placed like a joining client (user 2026-11-22).
  - Joining client: candidates = all blocks. In each event in which it is marked 1 it keeps the candidates that were
    hot (all their observed members inside), when marked 0 those that were not hot, NA: no change; it joins when one
    candidate is left. Until then it is "not placed" and does not cut blocks. Leaving client: removed from its block.
  - If a client's candidate set becomes empty (its marks contradict every block), it is counted and its candidates
    are reset to all current blocks (FLAG: the user's rule does not cover this case; counted in every report).
Versions (marks per event and client: inside / outside / NA)
  a  plan sets: inside = the clients of the event's hot truth sets (leaf or upper), outside = all others; no NA.
  b  alarm matrix: inside = the event's 1s, NA = its NA, outside = the rest (every 0 cuts; NA as above, FLAG: the
     user's NA rule is stated for c and applied here alike).
  c  delay-confirmed (D1 / D2 / D3, the detector's F1 input): a client marked 0 by the delay rule is outside (also
     when it alarmed); a client marked 1 by the delay rule is inside; a client with no delay mark is inside if it
     alarmed, else NA.
"""
from __future__ import annotations

import time
from collections import defaultdict
from itertools import count


class Refine:
    def __init__(self, clients):
        self._ids = count()
        b = next(self._ids)
        self.block = {b: set(clients)}          # block id -> placed clients
        self.whole = {b: 0}
        self.cuts = {b: 0}
        self.of = {c: b for c in clients}       # client -> block id
        self.children = {}                      # cut block id -> (inside id, outside id)
        self.pending = {}                       # client -> set of candidate block ids
        self.contradictions = 0

    # -- churn ----------------------------------------------------------------------------------------------
    def join(self, c):
        self.pending[c] = set(self.block)

    def leave(self, c):
        b = self.of.pop(c, None)
        if b is not None:
            self.block[b].discard(c)
            if not self.block[b]:
                self._drop(b)
        self.pending.pop(c, None)

    def _drop(self, b):
        self.block.pop(b, None)
        self.whole.pop(b, None)
        self.cuts.pop(b, None)

    def _resolve(self, cands):
        out, st = set(), list(cands)
        while st:
            x = st.pop()
            if x in self.children:
                st.extend(y for y in self.children[x] if y is not None)
            elif x in self.block:
                out.add(x)
        return out

    # -- one event ------------------------------------------------------------------------------------------
    def add(self, inside, outside, na):
        """inside / outside / na: sets of clients (present ones). Clients not placed do not cut."""
        touched_in, touched_out, touched_na = defaultdict(set), defaultdict(set), defaultdict(set)
        for c in inside:
            b = self.of.get(c)
            if b is not None:
                touched_in[b].add(c)
        for c in outside:
            b = self.of.get(c)
            if b is not None:
                touched_out[b].add(c)
        for c in na:
            b = self.of.get(c)
            if b is not None:
                touched_na[b].add(c)
        hot = set()
        for b in list(self.block):
            i, o = touched_in.get(b), touched_out.get(b)
            if i and o:
                self.cuts[b] += 1
                bi, bo = next(self._ids), next(self._ids)
                self.block[bi], self.block[bo] = set(i), set(o)
                self.whole[bi] = self.whole[bo] = 0
                self.cuts[bi] = self.cuts[bo] = 0
                for c in i:
                    self.of[c] = bi
                for c in o:
                    self.of[c] = bo
                for c in touched_na.get(b, ()):
                    del self.of[c]
                    self.pending[c] = {bi, bo}
                # members neither observed nor NA (should not occur): treated as NA
                rest = self.block[b] - i - o - touched_na.get(b, set())
                for c in rest:
                    del self.of[c]
                    self.pending[c] = {bi, bo}
                self.children[b] = (bi, bo)
                self._drop(b)
                hot.add(bi)
            elif i or o:
                self.whole[b] += 1
                if i:
                    hot.add(b)
        # not-placed clients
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

    def groups(self):
        return [frozenset(m) for m in self.block.values() if len(m) >= 2]

    def placed(self):
        return set(self.of)


# ---------------------------------------------------------------------------------------------------------------
# scoring helpers (fast; contingency counts)
def pair_scores(blocks, leaf_of, clients):
    """Pair precision / recall against the true leaves over all clients (a client in no output block is a singleton)."""
    from collections import Counter
    c2 = lambda n: n * (n - 1) // 2  # noqa: E731
    tp = pred = 0
    for b in blocks:
        cnt = Counter(leaf_of.get(c) for c in b)
        tp += sum(c2(v) for k, v in cnt.items() if k is not None)
        pred += c2(len(b))
    true = sum(c2(v) for v in Counter(leaf_of[c] for c in clients if c in leaf_of).values())
    return (tp / pred if pred else None), (tp / true if true else None)


def leaf_f1(blocks, leaves):
    """Mean over true leaves (>= 2 clients) of the best F1 against an output block (as factor_report.leaf_f1_groups)."""
    vals = []
    for m in leaves.values():
        if len(m) < 2:
            continue
        best = 0.0
        for b in blocks:
            inter = len(b & m)
            if inter:
                best = max(best, 2 * inter / (len(b) + len(m)))
        vals.append(best)
    return sum(vals) / len(vals) if vals else None


def block_kinds(blocks, leaves):
    out = defaultdict(int)
    for b in blocks:
        hit = [n for n, m in leaves.items() if b & m]
        if len(hit) == 1:
            out["whole leaf" if b == leaves[hit[0]] else "part of a leaf"] += 1
        elif all(leaves[n] <= b for n in hit):
            out["union of whole leaves"] += 1
        else:
            out["mixed"] += 1
    return dict(out)


KS = (3, 5, 8, 18, 50, 100)


def run_stream(clients, events, marks, leaves, own_of, churn=None):
    """events: list; marks(i) -> (inside, outside, na) for event i; leaves: name -> set; own_of(i) -> set of leaf
    names congested in event i (own events). churn: {"join": {c: i}, "leave": {c: i}} (event index).
    Returns scores at K, per-leaf first output (tree / own events), 0.8-and-stay events, not-placed share, cost."""
    churn = churn or {"join": {}, "leave": {}}
    start = [c for c in clients if c not in churn["join"]]
    R = Refine(start)
    leaf_of = {c: n for n, m in leaves.items() for c in m}
    n_own = defaultdict(int)
    first = {}
    scores, series, cost, unplaced = {}, [], [], []
    joined_at, placed_at = {}, {}
    for i in range(len(events)):
        for c, j in churn["join"].items():
            if j == i:
                R.join(c)
                joined_at[c] = i
        for c, j in churn["leave"].items():
            if j == i:
                R.leave(c)
        present = {c for c in clients if (churn["join"].get(c, -1) <= i) and (churn["leave"].get(c, 10 ** 9) > i)}
        ins, out, na = marks(i)
        ins, out, na = ins & present, out & present, na & present
        t = time.perf_counter()
        R.add(ins, out, na)
        cost.append(time.perf_counter() - t)
        for n in own_of(i):
            n_own[n] += 1
        G = R.groups()
        gs = set(G)
        for n, m in leaves.items():
            mp = m & present
            if len(mp) >= 2 and n not in first and frozenset(mp) in gs:
                first[n] = (i + 1, n_own[n])
        for c in list(joined_at):
            if c not in placed_at and c in R.of:
                b = R.block[R.of[c]]
                maj = max(leaves, key=lambda n: len(leaves[n] & b))
                placed_at[c] = (i + 1, maj == leaf_of.get(c))
        live = {n: m & present for n, m in leaves.items()}
        p, r = pair_scores(G, {c: n for n, m in live.items() for c in m}, present)
        f = leaf_f1(G, live)
        series.append((p, r, f))
        unplaced.append(len(R.pending) / max(len(present), 1))
        if (i + 1) in KS or i == len(events) - 1:
            scores[i + 1] = {"prec": p, "rec": r, "lf1": f, "groups": len(G),
                             "true": sum(1 for m in live.values() if len(m) >= 2), "kinds": block_kinds(G, live),
                             "unplaced": unplaced[-1]}

    def stay(idx):
        last_bad = max((k for k, v in enumerate(series) if v[idx] is None or v[idx] < 0.8), default=-1)
        return last_bad + 2 if last_bad + 1 < len(series) else None
    return {"scores": scores, "first": first, "rec80": stay(1), "lf80": stay(2),
            "unplaced": [round(u, 4) for u in unplaced], "cost_ms": [round(1000 * c, 4) for c in cost],
            "contradictions": R.contradictions, "joined": joined_at, "placed": placed_at,
            "final_blocks": [sorted(g) for g in R.groups()]}
