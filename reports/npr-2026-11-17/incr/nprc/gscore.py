#!/usr/bin/env python3
"""Grouping scores per event (user 2026-11-22 decision for the paper; shared by vote_eval.py and synth_refine.py).

Every event, for the reader's reported groups (a partition of the placed clients; NPR trees: the smallest reported
group per client; groups of any size, a placed client alone is a group of one):
  FlowBot (Song et al., ICNP 2023, eq. 2-3): precision = (1/N) sum over groups of the members whose true leaf is the
    group's most common true leaf; recall = (1/N) sum over true leaves of the members in the leaf's most common group;
    F1 = harmonic mean. Two conventions for clients not placed:
      'own'  - each counts as a group of its own; N = all present clients;
      'excl' - left out; N = placed clients, sums over placed clients only.
    A client in no true leaf counts as a leaf of its own (FLAG).
  Strict (as Hayes et al., ToN 2020): a true leaf (>= 2 present clients) is exactly correct when one reported group
    equals the set of all its present clients. A member that is not placed makes the leaf not exact (it is in no
    group). NA marks have no direct effect: only the reported groups at that moment count (an NA member stays in its
    group unless the reader removed it). Same rule for every reader.
  Strict 95 % (user 2026-11-23; the REPORTED strict measure, exact kept as a side column): a true leaf (>= 2 present
    clients) counts when one reported group holds at least 95 % of its present members and at least 95 % of that
    group's members belong to the leaf. Not-placed members are in no group (they count against the 95 %). For leaves
    of fewer than 20 clients 95 % of the members means all of them.
  Side columns: pair precision / pair recall ('miss': a client not placed misses its pairs; 'excl': its pairs left
    out), leaf F1 (mean best F1 per true leaf), block kinds.
Snapshots: after K = 1, 2, 3, 5, 7, 8, 10, 18, 50, 100 tree events and at the end; per true leaf, right after its
k-th own event (k = 1..20): exact or not, its FlowBot recall part (members in its most common reported group / leaf
size) and precision part (members of that group in this leaf / group size), convention 'own' (a not-placed member is
a group of one; ties between groups: the larger count, then the higher precision part, FLAG).
Own event of a leaf (one rule for every data set, 2026-11-23): an event in which the leaf's own link (the plan's
congestion target is the leaf itself) is congested; events in which only an upstream link (a parent node, 'up', the
root) is congested are tree events, not own events; an event with the leaf and an upstream link both congested is an
own event. Emulation: the leaf is named in the event's plan 'hot' list; simulation: a plan window of the leaf covers
t0 (window start <= t0 <= end + 0.5 s); synthetic: the leaf is drawn congested on its own ('up' events, every leaf
together, are not own events). Reach: first event at which FlowBot F1 is >= 0.80 / 0.90, and the event after which it stays so.
"""
from collections import Counter

KS = (1, 2, 3, 5, 7, 8, 10, 18, 50, 100)
NEAR = 0.95   # strict measure (user 2026-11-23): one group holds >= 95 % of the leaf and >= 95 % of it is the leaf
OWN_K = 10 ** 9   # 2026-11-23 18:00: every own event is kept (was 20)
c2 = lambda n: n * (n - 1) // 2  # noqa: E731


def score(groups, placed, present, leaf_of, L):
    """groups: list of client sets (placed clients); L: leaf -> present size. Returns dict, exact leaves, leaf share."""
    tp = pred = 0
    best, kinds, exact, near = {}, Counter(), set(), set()
    gmax_sum = 0
    leafmax, leafbest = {}, {}
    for g in groups:
        cnt = Counter(leaf_of.get(c, ("_", c)) for c in g)
        gmax_sum += max(cnt.values())
        for n, v in cnt.items():
            if v > leafmax.get(n, 0):
                leafmax[n] = v
            cand = (v, v / len(g))
            if cand > leafbest.get(n, (0, 0.0)):
                leafbest[n] = cand
            if n in L and v >= NEAR * L[n] and v >= NEAR * len(g):
                near.add(n)
        if len(g) < 2:
            continue
        tp += sum(c2(v) for v in cnt.values())
        pred += c2(len(g))
        for n, v in cnt.items():
            if n in L:
                f = 2 * v / (len(g) + L[n])
                if f > best.get(n, 0):
                    best[n] = f
        if len(cnt) == 1:
            n, v = next(iter(cnt.items()))
            if n in L and v == L[n]:
                kinds["whole leaf"] += 1
                exact.add(n)
            else:
                kinds["part of a leaf"] += 1
        elif all(n in L and v == L[n] for n, v in cnt.items()):
            kinds["union of whole leaves"] += 1
        else:
            kinds["mixed"] += 1
    N = len(present)
    unpl = [c for c in present if c not in placed]
    Np = N - len(unpl)
    unpl_leaf = Counter(leaf_of.get(c, ("_", c)) for c in unpl)
    rec_own = sum(max(leafmax.get(n, 0), 1 if unpl_leaf.get(n) else 0) for n in set(leafmax) | set(unpl_leaf))
    fb = {}
    for conv, P, R in (("own", (gmax_sum + len(unpl)) / N if N else None, rec_own / N if N else None),
                       ("excl", gmax_sum / Np if Np else None, sum(leafmax.values()) / Np if Np else None)):
        F = 2 * P * R / (P + R) if P and R else 0.0
        fb[conv] = (P, R, F)
    true_all = sum(c2(v) for v in L.values())
    pc = Counter(leaf_of[c] for c in placed if c in leaf_of)
    true_pl = sum(c2(v) for v in pc.values())
    lv = [best.get(n, 0.0) for n, s in L.items() if s >= 2]
    nl = sum(1 for s in L.values() if s >= 2)
    share = {}
    for n in L:
        if L[n] < 2:
            continue
        v, pr = leafbest.get(n, (0, 0.0))
        if unpl_leaf.get(n) and v <= 1:
            v, pr = 1, 1.0                 # most common group is a not-placed member alone ('own' convention)
        share[n] = (v / L[n], pr)
    big = {n for n in L if L[n] >= 2}
    return {"fb": fb, "exact": len(exact & big) / nl if nl else None, "near": len(near & big) / nl if nl else None,
            "prec": tp / pred if pred else None, "rec_miss": tp / true_all if true_all else None,
            "rec_excl": tp / true_pl if true_pl else None, "lf1": sum(lv) / len(lv) if lv else None,
            "groups": sum(1 for g in groups if len(g) >= 2), "kinds": dict(kinds),
            "unplaced": len(unpl) / N if N else None}, (exact, near), share


class Track:
    def __init__(self, clients, leaves, n_ev):
        self.leaf_of = {c: n for n, m in leaves.items() for c in m}
        self.leaves, self.n_ev, self.clients = leaves, n_ev, list(clients)
        self.L = {n: len(m) for n, m in leaves.items()}
        self.first, self.scores, self.cost = {}, {}, []
        self.f1 = {"own": [], "excl": []}
        self.own_seen = {}
        self.ownsnap = {n: {} for n in leaves}
        self.last_i = -1

    def update(self, i, groups, placed, n_own, cost, present=None, force=False):
        if present is None:
            present, L = set(self.clients), self.L
        else:
            L = {n: len(m & present) for n, m in self.leaves.items()}
        sc, (exact, near), share = score([g for g in groups if g], placed, present, self.leaf_of, L)
        self.cost.append(round(1000 * cost, 4))
        self.last_i = i
        for conv in ("own", "excl"):
            self.f1[conv].append(sc["fb"][conv][2])
        for n in exact:
            if n not in self.first:
                self.first[n] = (i + 1, n_own.get(n, 0))
        for n in self.leaves:
            k = n_own.get(n, 0)
            if k != self.own_seen.get(n, 0):
                self.own_seen[n] = k
                if k <= OWN_K and L.get(n, 0) >= 2:
                    rp, pp = share.get(n, (0.0, 0.0))
                    mem = self.leaves[n] & present
                    up = sum(1 for c in mem if c not in placed) / len(mem) if mem else 0.0
                    self.ownsnap[n][k] = [n in exact, round(rp, 4), round(pp, 4), i + 1, n in near, round(up, 4)]
        if (i + 1) in KS or i == self.n_ev - 1 or force:
            if i == self.n_ev - 1 or force:
                gid = {c: k for k, g in enumerate(groups) for c in g}
                sc["split"] = {n: [len(m), len({gid[c] for c in m if c in gid}) > 1, any(c not in gid for c in m)]
                               for n, m in self.leaves.items() if len(m) >= 2}
            self.scores[i + 1] = sc

    def result(self, stopped=None):
        def reach(x, lv):
            first = next((k + 1 for k, v in enumerate(x) if v >= lv), None)
            bad = max((k for k, v in enumerate(x) if v < lv), default=-1)
            stay = bad + 2 if bad + 1 < len(x) else None
            return first, stay
        return {"scores": self.scores, "first": self.first, "cost_ms": self.cost, "stopped_at": stopped,
                "reach": {conv: {str(lv): reach(self.f1[conv], lv) for lv in (0.8, 0.9)} for conv in self.f1},
                "ownsnap": self.ownsnap}


def smallest(groups):
    """NPR trees: smallest reported group per client -> (partition, placed)."""
    small = {}
    for g in sorted(groups, key=lambda g: (-len(g), sorted(g))):
        for c in g:
            small[c] = g
    part = {}
    for c, g in small.items():             # each client only in its own smallest group (a partition; fixed 2026-11-23)
        part.setdefault(g, set()).add(c)
    return list(part.values()), set(small)
