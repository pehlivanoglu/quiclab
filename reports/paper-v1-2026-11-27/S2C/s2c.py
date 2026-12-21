#!/usr/bin/env python3
"""S2-C Task 1: Adjusted Rand Index next to end F1, at the same instants, population and weighting. Read only.

    s2c.py rows --kind emu|sim [--jobs N]   -> scratchpad s2c/rows-<kind>.jsonl   (s2b.one unchanged, with the hook below)
    s2c.py check                            ARI formula against sklearn.metrics.adjusted_rand_score on one run

End F1 (gscore.Track, unchanged): for every true leaf with >= 2 present clients, right after its k-th own event the
FlowBot recall part rp and precision part pp of that leaf are stored (ownsnap[leaf][k]); 'end' takes each leaf's last own
event; pooled over all leaves of all runs of a set, weighted by leaf size: P = sum(size pp) / sum(size), R likewise,
F1 = 2PR / (P + R) (fb_report.own_fb). Population: the run's present clients (the event list's clients, sub-ctrl not
among them), a client in no true leaf a leaf of its own, a not-placed client a group of its own ('own').
ARI here: at exactly those instants (the event of each leaf's last own event), over the same present clients, the
method's reported partition at that event against the true partition (true leaves; a client in no leaf alone), with
  (a) every not-placed client a group of its own;
  (b) the not-placed clients left out of both partitions (and the share left out stored).
Stored into the same ownsnap entry (fields 6, 7, 8: ari_a, ari_b, share left out), so 'end' picks the same instant; pooled
over leaves weighted by leaf size, as end F1.
Formula (Hubert and Arabie 1985): ARI = (sum_ij C(n_ij, 2) - E) / (0.5 (sum_i C(a_i, 2) + sum_j C(b_j, 2)) - E),
E = sum_i C(a_i, 2) sum_j C(b_j, 2) / C(n, 2); n_ij the contingency table of the two partitions. Degenerate cases
(both partitions all singletons or both one block: denominator 0): ARI = 1 if the partitions are equal, else 0
(sklearn's convention, checked).
"""
from __future__ import annotations

import json
import os
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
P1 = HERE.parent
sys.path[:0] = [str(P1 / "S2B")]
import s2b  # noqa: E402  (sets every path)
import gscore  # noqa: E402

SCR = Path("/home/ubuntu/analysis-cache/paper-v1-2026-11-27/s2c")
END = os.environ.get("S2C_END") == "1"   # add the end-of-run entry (ownsnap key 0); rows go to *-end.jsonl
c2 = lambda n: n * (n - 1) / 2  # noqa: E731


def ari(lab_a, lab_b):
    """lab_a, lab_b: dict client -> label over the same clients"""
    cs = list(lab_a)
    n = len(cs)
    if n < 2:
        return 1.0
    nij = Counter((lab_a[c], lab_b[c]) for c in cs)
    a = Counter(lab_a[c] for c in cs)
    b = Counter(lab_b[c] for c in cs)
    s_ij = sum(c2(v) for v in nij.values())
    s_a = sum(c2(v) for v in a.values())
    s_b = sum(c2(v) for v in b.values())
    e = s_a * s_b / c2(n)
    den = 0.5 * (s_a + s_b) - e
    if den == 0:
        return 1.0 if s_ij == s_a == s_b else 0.0
    return (s_ij - e) / den


def aris(groups, placed, present, leaf_of):
    truth = {c: ("L", leaf_of[c]) if c in leaf_of else ("S", c) for c in present}
    gid = {c: k for k, g in enumerate(groups) for c in g if c in present}
    pa = {c: ("G", gid[c]) if c in gid else ("S", c) for c in present}
    inb = [c for c in present if c in gid]
    out = 1 - len(inb) / len(present) if present else 0.0
    xb = ari({c: truth[c] for c in inb}, {c: pa[c] for c in inb}) if len(inb) >= 2 else None
    return round(ari(truth, pa), 6), (None if xb is None else round(xb, 6)), round(out, 6)


_orig = gscore.Track.update


def update(self, i, groups, placed, n_own, cost, present=None, force=False):
    before = {n: len(v) for n, v in self.ownsnap.items()}
    _orig(self, i, groups, placed, n_own, cost, present, force)
    new = [n for n, v in self.ownsnap.items() if len(v) != before[n]]
    last = END and i == self.n_ev - 1
    if not new and not last:
        return
    pres = set(self.clients) if present is None else present
    x = aris([g for g in groups if g], placed, pres, self.leaf_of)
    for n in new:
        k = max(self.ownsnap[n], key=int)
        e = self.ownsnap[n][k]
        if len(e) == 6:
            e += list(x)
    if last:
        # end of the run (S2C_END=1 only): the groups after the run's last event, every true leaf with >= 2 present
        # clients, same fields as an ownsnap entry, stored under key 0 (no own-event count is 0)
        L = self.L if present is None else {n: len(m & present) for n, m in self.leaves.items()}
        _sc, (exact, near), share = gscore.score([g for g in groups if g], placed, pres, self.leaf_of, L)
        for n in self.leaves:
            if L.get(n, 0) >= 2:
                rp, pp = share.get(n, (0.0, 0.0))
                mem = self.leaves[n] & pres
                up = sum(1 for c in mem if c not in placed) / len(mem) if mem else 0.0
                self.ownsnap[n][0] = [n in exact, round(rp, 4), round(pp, 4), i + 1, n in near, round(up, 4)] + list(x)


gscore.Track.update = update


def check():
    import numpy as np
    sys.path.insert(0, "/home/ubuntu/Research/Repos/multirelay/flowbot/.venv/lib/python3.8/site-packages")
    rng = np.random.default_rng(0)
    res = []
    for _ in range(2000):
        n = int(rng.integers(2, 40))
        a = {c: int(rng.integers(0, rng.integers(1, 8))) for c in range(n)}
        b = {c: int(rng.integers(0, rng.integers(1, 8))) for c in range(n)}
        res.append((list(a.values()), list(b.values()), ari(a, b)))
    (SCR / "ari-check.json").write_text(json.dumps(res))
    print("written", len(res))


if __name__ == "__main__":
    a = sys.argv[1:]
    SCR.mkdir(parents=True, exist_ok=True)
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    if a[0] == "check":
        check()
        sys.exit()
    kind = a[a.index("--kind") + 1]
    its = [i for i in s2b.items() if i[0] == kind]
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i[1][2] in keep]
    print(len(its), flush=True)
    out = SCR / ((f"rows-{kind}-test" if "--only" in a else f"rows-{kind}") + ("-end" if END else "") + ".jsonl")
    with Pool(jobs, maxtasksperchild=6) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(s2b.one_w, its), 1):
            fh.write(json.dumps(r, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else float(o)) + "\n")
            fh.flush()
            if k % 25 == 0 or "error" in r:
                print(k, r.get("run"), r.get("error", ""), flush=True)
