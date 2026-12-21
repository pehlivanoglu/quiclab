"""NPR-C reader (2026-11-22): persistent per-node martingales with count-conditional evidence. See DESIGN.md.

    rd = Reader(clients, alpha=0.05, refresh="doubling" | "fixed", ebh=False)
    rd.add(col)                       # col: 1 / 0 / nan per client (step12.matrix_col)
    rd.read((alpha,)) -> {"groups": {alpha: [tuple of client names, ...]}}   # same shape as the frozen readers

Tree: every node is tested (one martingale) while it is a leaf of the tree. When its E reaches 1 / alpha it gets up to
three children: A and B (clients placed on the two sides of its current proposal) and R (the rest: clients whose
votes do not yet tie them to one side). R is an ordinary node (tested, may split); the parent keeps counting the votes
of R's clients and moves a client from R to A or B when its votes reach 1 / alpha.

Placement votes of client c for a split (A, B): in every event where c is observed and the majority states of A and B
differ, c votes for the side whose state equals its own x. Likelihood ratio for "c belongs to side h" (c agrees with
h except for misses / false alarms, rate m) against "c agrees at random" (1/2): (2 (1 - m))^v_h (2 m)^v_other; c is
placed on h when it reaches |node| / alpha (Bonferroni over the node's clients; switch place="plain": 1 / alpha).
m = the parent's fitted on-state miss rate, capped at 0.25 (FLAG).

The frozen split procedure (npr.propose) is imported from the frozen copy and not changed.
"""
from __future__ import annotations

import math

import numpy as np
from scipy.special import gammaln, logsumexp

import npr  # frozen copy (npr_b_incr puts it first on sys.path)

PRIOR = 0.5
M_CAP = 0.25


def _lbin_vec(x, n, p):
    p = min(max(p, 1e-9), 1 - 1e-9)
    return gammaln(n + 1) - gammaln(x + 1) - gammaln(n - x + 1) + x * math.log(p) + (n - x) * math.log1p(-p)


def _lchoose(n, k):
    return gammaln(n + 1) - gammaln(k + 1) - gammaln(n - k + 1)


class Node:
    def __init__(self, members, born):
        self.members = set(int(c) for c in members)
        self.events = []            # past events with >= 1 alarm among the members (at the time)
        self.side = None            # client -> True (side A) / False (side B) of the current proposal
        self.logE = 0.0
        self.next_refresh = 1
        self.children = None        # (A, B, R) once split; R may be None
        self.votes = {}             # split node: client in R -> [v_A, v_B]
        self.m_place = 0.1
        self.born = born
        self._reset_fit()

    def _reset_fit(self):
        self.ps = {"00": PRIOR, "01": PRIOR, "10": PRIOR, "11": PRIOR}
        self.on_n, self.on_miss = 2 * PRIOR, PRIOR
        self.off_n, self.off_one = 2 * PRIOR, PRIOR

    def fit_update(self, a, xa, b, xb):
        if a == 0 or b == 0:
            return
        za, zb = 2 * xa >= a, 2 * xb >= b
        self.ps[f"{int(za)}{int(zb)}"] += 1
        for z, n, x in ((za, a, xa), (zb, b, xb)):
            if z:
                self.on_n += n
                self.on_miss += n - x
            else:
                self.off_n += n
                self.off_one += x

    def factor(self, a, xa, b, xb):
        k = xa + xb
        if a == 0 or b == 0 or k == 0 or k == a + b:
            return 0.0
        m = self.on_miss / self.on_n
        f = self.off_one / self.off_n
        tot = sum(self.ps.values())
        lo, hi = max(0, k - b), min(a, k)
        x = np.arange(lo, hi + 1)
        terms = []
        for s, c in self.ps.items():
            pa = 1 - m if s[0] == "1" else f
            pb = 1 - m if s[1] == "1" else f
            terms.append(math.log(c / tot) + _lbin_vec(x, a, pa) + _lbin_vec(k - x, b, pb))
        lq = logsumexp(np.vstack(terms), axis=0)
        lq = lq - logsumexp(lq)
        lp0 = _lchoose(a, xa) + _lchoose(b, k - xa) - _lchoose(a + b, k)
        return float(lq[xa - lo] - lp0)

    def place_lr(self, v):
        m = min(max(self.m_place, 1e-6), M_CAP)
        la = v[0] * math.log(2 * (1 - m)) + v[1] * math.log(2 * m)
        lb = v[1] * math.log(2 * (1 - m)) + v[0] * math.log(2 * m)
        return la, lb


class Reader:
    def __init__(self, clients, alpha=0.05, refresh="doubling", ebh=False, place="bonferroni"):
        self.clients = list(clients)
        self.place = place                               # "bonferroni": 1 / alpha * |node| per client; "plain": 1 / alpha
        self.alpha = alpha
        self.thr = math.log(1 / alpha)
        self.refresh = refresh
        self.ebh = ebh
        self.cols = []                                   # per event: (set of 1s, set of NA)
        self.ever = np.zeros(len(self.clients), bool)
        self.root = Node(range(len(self.clients)), 0)
        self.leaf_of = {c: self.root for c in range(len(self.clients))}   # client -> its tree leaf
        self.accepted = []                               # (event, node size, (|A|, |B|, |R|))
        self.moves = 0

    # ---------- helpers ----------
    @staticmethod
    def _state(members, ones, na):
        obs = [c for c in members if c not in na]
        if not obs:
            return None
        return 2 * sum(c in ones for c in obs) >= len(obs)

    def leaves(self):
        out, st = [], [self.root]
        while st:
            nd = st.pop()
            if nd.children:
                st += [c for c in nd.children if c is not None]
            else:
                out.append(nd)
        return out

    def nodes(self):
        out, st = [], [self.root]
        while st:
            nd = st.pop()
            out.append(nd)
            if nd.children:
                st += [c for c in nd.children if c is not None]
        return out

    def _matrix(self, nd):
        mem = sorted(nd.members)
        pos = {c: i for i, c in enumerate(mem)}
        X = np.zeros((len(mem), len(nd.events)))
        for j, e in enumerate(nd.events):
            ones, na = self.cols[e]
            for c in ones & nd.members:
                X[pos[c], j] = 1.0
            for c in na & nd.members:
                X[pos[c], j] = np.nan
        return mem, X

    def _propose(self, nd):
        """Frozen procedure b on the node's past events; the fit counts of the new split from the same events."""
        if self.refresh == "fixed" and nd.side is not None:
            return
        if len(nd.members) < 2 or not nd.events:
            return
        mem, X = self._matrix(nd)
        prop = npr.propose(X)
        if prop is None:
            return
        g1 = prop[0]
        nd.side = {c: bool(g1[i]) for i, c in enumerate(mem)}
        nd._reset_fit()
        for j in range(X.shape[1]):
            col = X[:, j]
            obs = ~np.isnan(col)
            nd.fit_update(int(np.sum(obs & g1)), int(np.nansum(col[g1])), int(np.sum(obs & ~g1)),
                          int(np.nansum(col[~g1])))

    def _remove(self, nd, c):
        """Remove client c from nd's subtree (used when a client moves from R to A or B)."""
        st = [nd]
        while st:
            n_ = st.pop()
            if c not in n_.members:
                continue
            n_.members.discard(c)
            if n_.side is not None:
                n_.side.pop(c, None)
            n_.votes.pop(c, None)
            if n_.children:
                st += [x for x in n_.children if x is not None]

    def _insert(self, nd, c):
        """Insert client c into nd; inside a split node it goes to that node's R (created if needed) with new votes."""
        while True:
            nd.members.add(c)
            if not nd.children:
                self.leaf_of[c] = nd
                return
            A, B, R = nd.children
            if R is None:
                R = Node([], len(self.cols))
                nd.children = (A, B, R)
            nd.votes[c] = [0, 0]
            nd = R

    def _pthr(self, nd):
        return self.thr + (math.log(max(len(nd.members), 1)) if self.place == "bonferroni" else 0.0)

    def _refresh_schedule(self, nd):
        while nd.next_refresh <= len(nd.events):
            nd.next_refresh *= 2

    # ---------- one event ----------
    def add(self, col: np.ndarray) -> None:
        t = len(self.cols)
        ones = set(np.flatnonzero(col == 1).tolist())
        na = set(np.flatnonzero(np.isnan(col)).tolist())
        self.cols.append((ones, na))
        for c in ones:
            self.ever[c] = True
        leaves = self.leaves()
        # 1. evidence with the proposals made from events before t, then the fit update with event t
        cnt = {}
        for c in na:
            nd = self.leaf_of[c]
            if nd.side is not None and c in nd.side:
                cnt.setdefault(id(nd), [0, 0, 0, 0])[2 + nd.side[c]] += 1     # NA on B / A
        hit = set()
        for c in ones:
            nd = self.leaf_of[c]
            hit.add(id(nd))
            if nd.side is not None and c in nd.side:
                cnt.setdefault(id(nd), [0, 0, 0, 0])[nd.side[c]] += 1         # 1s on B / A
        for nd in leaves:
            if nd.side is None:
                continue
            nA = sum(nd.side.values())
            nB = len(nd.side) - nA
            xb, xa, nab, naa = cnt.get(id(nd), [0, 0, 0, 0])
            a, b = nA - naa, nB - nab
            nd.logE += nd.factor(a, xa, b, xb)
            nd.fit_update(a, xa, b, xb)
        # 2. node events (every node on the path of an alarming client)
        for nd in self.nodes():
            if ones & nd.members:
                nd.events.append(t)
        # 3. votes of R clients of split nodes; move a client to A / B at 1 / alpha
        for nd in [n for n in self.nodes() if n.votes]:
            if not (ones & nd.members):
                continue
            A, B, R = nd.children
            za, zb = self._state(A.members, ones, na), self._state(B.members, ones, na)
            if za is None or zb is None or za == zb:
                continue
            for c in list(nd.votes):
                if c in na:
                    continue
                v = nd.votes[c]
                v[0 if za == (c in ones) else 1] += 1
                la, lb = nd.place_lr(v)
                if max(la, lb) >= self._pthr(nd):
                    del nd.votes[c]
                    self._remove(R, c)
                    self._insert(A if la >= lb else B, c)
                    self.moves += 1
        # 4. acceptance (per node at alpha, or e-BH over the tested nodes: switch C4)
        leaves = self.leaves()
        cand = [nd for nd in leaves if nd.side is not None and len(nd.members) >= 2]
        if self.ebh and cand:
            K = len(cand)
            order = sorted(cand, key=lambda n: -n.logE)
            kstar = max((r + 1 for r, n in enumerate(order) if n.logE >= math.log(K / (self.alpha * (r + 1)))),
                        default=0)
            acc = order[:kstar]
        else:
            acc = [nd for nd in cand if nd.logE >= self.thr]
        for nd in acc:
            self._split(nd, t)
        # 5. proposals on the doubling schedule (events <= t; used from t + 1)
        for nd in self.leaves():
            if len(nd.events) >= nd.next_refresh:
                self._propose(nd)
                self._refresh_schedule(nd)

    def _split(self, nd, t):
        sA = [c for c, s in nd.side.items() if s]
        sB = [c for c, s in nd.side.items() if not s]
        nd.m_place = nd.on_miss / nd.on_n
        A, B, R, votes = [], [], [], {}
        for c in nd.members:
            v = [0, 0]
            for e in nd.events:
                ones, na = self.cols[e]
                if c in na:
                    continue
                za, zb = self._state(sA, ones, na), self._state(sB, ones, na)
                if za is None or zb is None or za == zb:
                    continue
                v[0 if za == (c in ones) else 1] += 1
            la, lb = nd.place_lr(v)
            pt = self._pthr(nd)
            if la >= pt and la >= lb:
                A.append(c)
            elif lb >= pt:
                B.append(c)
            else:
                R.append(c)
                votes[c] = v
        if not A or not B:
            nd.logE = 0.0               # the split cannot be placed yet: keep the node, test again from 1 (FLAG)
            return
        kids = []
        for part in (A, B, R):
            if not part:
                kids.append(None)
                continue
            ch = Node(part, t + 1)
            ch.events = [e for e in nd.events if self.cols[e][0] & ch.members]
            self._propose(ch)                     # from events <= t; its evidence starts at t + 1
            self._refresh_schedule(ch)
            for c in part:
                self.leaf_of[c] = ch
            kids.append(ch)
        nd.children = tuple(kids)
        nd.votes = votes
        self.accepted.append((t, len(nd.members), (len(A), len(B), len(R))))

    def provisional(self) -> list:
        """Provisional output (user 2026-11-22; a view, the reader's state is unchanged): the confirmed tree, with every
        R client placed on its current majority side (v_A > v_B -> A's group, v_B > v_A -> B's group, tie -> stays in R;
        FLAG: placed into A / B only, not deeper), plus, for every tree leaf with a proposal, its two proposed sides as
        groups (no confirmation). Same output filter as read()."""
        mem = {id(n): set(n.members) for n in self.nodes()}
        for nd in self.nodes():
            if not nd.votes:
                continue
            A, B, R = nd.children
            for c, v in nd.votes.items():
                if v[0] == v[1]:
                    continue
                tgt = A if v[0] > v[1] else B
                st = [R] if R is not None else []
                while st:                                  # out of R's subtree
                    n_ = st.pop()
                    mem[id(n_)].discard(c)
                    if n_.children:
                        st += [x for x in n_.children if x is not None]
                mem[id(tgt)].add(c)
        sets = list(mem.values())
        for nd in self.leaves():
            if nd.side is None:
                continue
            for s_ in (True, False):
                sets.append({c for c, x in nd.side.items() if x == s_ and c in mem[id(nd)]})
        G, seen = [], set()
        for m in sets:
            g = tuple(self.clients[c] for c in sorted(m) if self.ever[c])
            if len(g) >= 2 and g not in seen:
                seen.add(g)
                G.append(g)
        return G

    def read(self, alphas=(0.05,)) -> dict:
        G, seen = [], set()
        for nd in self.nodes():
            g = tuple(self.clients[c] for c in sorted(nd.members) if self.ever[c])
            if len(g) >= 2 and g not in seen:
                seen.add(g)
                G.append(g)
        return {"groups": {a: G for a in alphas}}
