#!/usr/bin/env python3
"""NPR-C pre-check (user 2026-11-22): the count-conditional per-event evidence on FIXED splits, on recorded events.

    precheck.py   -> precheck.md

Per event e, for a node split into sides A / B: observable members O = members not NA; k = alarms (1s) in O;
a = |A & O|, b = |B & O|; x = alarms in A & O.
  null      P0(x | k) = C(a, x) C(b, k - x) / C(a + b, k)       (alarming members a random k-subset of O)
  alternative q(x | k) proportional to sum_s pi_s Bin(x; a, p_A(s)) Bin(k - x; b, p_B(s)), s in {00, 01, 10, 11},
            p = 1 - m on an 'on' side, f on an 'off' side; pi_s, m, f fitted on events before e only (each side's state
            in a past event = majority of its observable members; +0.5 per state and per rate count; FLAG as in NPR).
            With one m and f for both sides, the s = 00 / 11 terms are exactly the null (Bin x Bin given the sum is
            hypergeometric), so events in which both sides are in the same state add (almost) nothing.
  E = product over events of q / P0; reaches 1 / alpha = 20?  Reported: final and max log10 E.

Splits tested (FIXED for the whole sequence; NOT proposed from past events as NPR-C will do, so the false splits
are found with look-ahead: this favours accepting them):
  false: (i) the NPR-B fragments of the emulation G1 sburst n24 / n40 runs (fragment vs rest of the leaf, run order and
         20 random orders); (ii) the synthetic NPR-B rho 0.4 fragments at event 700 (fragment vs rest of its leaf,
         700 events).
  true:  (iii) every pair of true leaves (>= 2 clients) in the 263 testbed development runs (node = the two leaves,
         run order); (iv) the synthetic pairs of true leaves (700 events, rho 0.4).
"""
import json
import random
import sys
import time
from math import lgamma, log
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
INC = HERE.parent
sys.path[:0] = [str(INC)]
import npr_b_incr as I  # noqa: E402
import step12  # noqa: E402

LOG20 = log(20)


def lchoose(n, k):
    return lgamma(n + 1) - lgamma(k + 1) - lgamma(n - k + 1)


def lbin(x, n, p):
    p = min(max(p, 1e-9), 1 - 1e-9)
    return lchoose(n, x) + x * log(p) + (n - x) * log(1 - p)


def lse(v):
    m = max(v)
    return m + log(sum(np.exp(np.array(v) - m)))


class Split:
    """Accumulates log E for a fixed split; the fit uses only events added before."""

    def __init__(self):
        self.ps = {s: 0.5 for s in ("00", "01", "10", "11")}
        self.on_n, self.on_miss = 1.0, 0.5     # +0.5 pseudo-count on misses and on hits (FLAG, as NPR's RATE_PRIOR)
        self.off_n, self.off_one = 1.0, 0.5
        self.logE = 0.0
        self.maxE = 0.0

    def factor(self, a, xa, b, xb):
        k = xa + xb
        if k == 0 or k == a + b or a == 0 or b == 0:
            return 0.0
        m = self.on_miss / self.on_n
        f = self.off_one / self.off_n
        tot = sum(self.ps.values())
        lo, hi = max(0, k - b), min(a, k)
        lq = []
        for x in range(lo, hi + 1):
            t = []
            for s, c in self.ps.items():
                pa = 1 - m if s[0] == "1" else f
                pb = 1 - m if s[1] == "1" else f
                t.append(log(c / tot) + lbin(x, a, pa) + lbin(k - x, b, pb))
            lq.append(lse(t))
        z = lse(lq)
        lq_x = lq[xa - lo] - z
        lp0 = lchoose(a, xa) + lchoose(b, k - xa) - lchoose(a + b, k)
        return lq_x - lp0

    def add(self, a, xa, b, xb):
        self.logE += self.factor(a, xa, b, xb)
        self.maxE = max(self.maxE, self.logE)
        za = None if a == 0 else 2 * xa >= a
        zb = None if b == 0 else 2 * xb >= b
        if za is None or zb is None:
            return
        self.ps[f"{int(za)}{int(zb)}"] += 1
        for z, n, x in ((za, a, xa), (zb, b, xb)):
            if z:
                self.on_n += n
                self.on_miss += n - x
            else:
                self.off_n += n
                self.off_one += x


def run_split(A, B, events):
    s = Split()
    for e in events:
        ones, na = e["ones"], e["na"]
        oa = [c for c in A if c not in na]
        ob = [c for c in B if c not in na]
        s.add(len(oa), sum(c in ones for c in oa), len(ob), sum(c in ones for c in ob))
    return s.logE / log(10), s.maxE / log(10)


def norm(e):
    return {"ones": set(e["ones"]), "na": set(e["na"])}


def summarise(L, name, res):
    fin = np.array([r[0] for r in res])
    mx = np.array([r[1] for r in res])
    L.append(f"| {name} | {len(res)} | {np.median(fin):.2f} / {np.percentile(fin, 90):.2f} / {fin.max():.2f} | "
             f"{np.median(mx):.2f} / {mx.max():.2f} | {np.mean(mx >= log(20, 10)):.3f} |")


def main():
    t0 = time.time()
    L = ["# NPR-C pre-check: count-conditional evidence on fixed splits (2026-11-22)\n",
         __doc__.split("\n\n", 2)[2].strip() + "\n",
         "log10(1 / alpha) = log10 20 = 1.30.\n",
         "| splits | n | final log10 E p50 / p90 / max | max over events of log10 E p50 / max | share with max >= 1.30 (accepted) |",
         "|---|---|---|---|---|"]
    rows = [json.loads(x) for x in (INC.parents[1] / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines()
            if x.strip()]
    # (i)
    fe, fe_perm, detail = [], [], []
    for r in rows:
        if not (r["run"].startswith("v4-G1-sburst-n24") or r["run"].startswith("v4-G1-sburst-n40")):
            continue
        cl = list(r["clients"])
        ev = r["cands"]["E1-0.5"]
        rd = I.ReaderBIncr(cl)
        for e in ev:
            rd.add(step12.matrix_col(e, cl))
        G = [frozenset(g) for g in rd.read((0.05,))["groups"][0.05]]
        leaf = frozenset(cl)
        evn = [norm(e) for e in ev]
        for g in G:
            if g == leaf:
                continue
            A, B = sorted(g), sorted(leaf - g)
            res = run_split(A, B, evn)
            fe.append(res)
            detail.append(f"{r['run']}: fragment {len(A)} vs {len(B)}, {len(ev)} events: final {res[0]:.2f}, max {res[1]:.2f}")
            for o in range(20):
                seq = list(evn)
                random.Random(o).shuffle(seq)
                fe_perm.append(run_split(A, B, seq))
    summarise(L, "false (i): emulation n24 / n40 NPR-B fragments, run order", fe)
    summarise(L, "false (i): same, 20 random orders each", fe_perm)
    # (iii)
    tr = []
    tr_by = {}
    for r in rows:
        if "error" in r or not r["truth"]:
            continue
        lv = [sorted(v["members"]) for v in r["truth"].values() if v["level"] == "leaf" and len(v["members"]) >= 2]
        evn = [norm(e) for e in r["cands"]["E1-0.5"]]
        for i in range(len(lv)):
            for j in range(i + 1, len(lv)):
                res = run_split(lv[i], lv[j], evn)
                tr.append(res)
                tr_by.setdefault(min(len(lv[i]), len(lv[j])), []).append(res)
    # (ii) and (iv): synthetic
    import synth_groups as S
    S.RHO = None
    clients, truth, events = S.synth()
    leaves = {n: sorted(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
    evn = [norm(e) for e in events]
    R = [json.loads(x) for x in (INC / "synth-groups-npr-b.jsonl").read_text().splitlines() if '"members"' in x]
    G = [frozenset(g) for g in R[-1]["members"]]
    sf = []
    for g in G:
        hit = [n for n, m in leaves.items() if g & set(m)]
        if len(hit) != 1 or g == frozenset(leaves[hit[0]]):
            continue
        rest = sorted(set(leaves[hit[0]]) - g)
        if len(g) < 2 or len(rest) < 2:
            continue
        sf.append(run_split(sorted(g), rest, evn[:R[-1]["event"]]))
    summarise(L, "false (ii): synthetic NPR-B rho 0.4 fragments at 700 events", sf)
    summarise(L, "true (iii): testbed pairs of true leaves, run order", tr)
    names = sorted(leaves, key=lambda n: len(leaves[n]))
    st = [run_split(leaves[a], leaves[b], evn) for i, a in enumerate(names) for b in names[i + 1:]]
    summarise(L, "true (iv): synthetic pairs of true leaves, 700 events", st)
    L.append("")
    L.append("True testbed pairs by the smaller leaf's size (share accepted; n):\n")
    L.append(", ".join(f"{k}: {np.mean([r[1] >= log(20, 10) for r in v]):.2f} (n {len(v)})" for k, v in sorted(tr_by.items())))
    L.append("")
    L.append("False splits (i), run order:\n")
    L += [f"- {d}" for d in detail]
    L.append(f"\nWall time {time.time() - t0:.0f} s, 1 core.\n")
    (HERE / "precheck.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__" and not sys.argv[1:]:
    main()


def heldout():
    """Fair version: fragments found by frozen NPR-B on the first part of the events, evidence summed on the rest only
    (what NPR-C does: the proposal uses events before t, the evidence events from t on)."""
    import synth_groups as S
    L = ["\n## Held-out version (fragment chosen on events 1..t0, evidence on t0+1..T only)\n",
         "| splits | n | final log10 E p50 / p90 / max | max log10 E p50 / max | share with max >= 1.30 |",
         "|---|---|---|---|---|"]
    rows = [json.loads(x) for x in (INC.parents[1] / "npr-step0b-2026-11-17" / "rows.jsonl").read_text().splitlines()
            if x.strip()]
    em = []
    for r in rows:
        if "error" in r or not r["truth"]:
            continue
        lv = [v for v in r["truth"].values() if v["level"] == "leaf"]
        if len(lv) != 1 or len(lv[0]["members"]) < 4:
            continue
        cl = sorted(lv[0]["members"])
        ev = [e for e in r["cands"]["E1-0.5"] if set(e["ones"]) & set(cl)]
        ev = [{"ones": [c for c in e["ones"] if c in cl], "na": {c: 1 for c in e["na"] if c in cl}} for e in ev]
        for o in range(21):
            seq = list(ev)
            if o:
                random.Random(o - 1).shuffle(seq)
            t0 = len(seq) // 2
            rd = I.ReaderBIncr(cl)
            for e in seq[:t0]:
                rd.add(step12.matrix_col(e, cl))
            G = [frozenset(g) for g in rd.read((0.05,))["groups"][0.05]]
            rest = [norm(e) for e in seq[t0:]]
            for g in G:
                if g == frozenset(cl):
                    continue
                em.append((len(cl),) + run_split(sorted(g), sorted(set(cl) - g), rest))
    for lo, hi in ((4, 8), (9, 16), (17, 40)):
        sub = [x[1:] for x in em if lo <= x[0] <= hi]
        if sub:
            summarise(L, f"false: emulation single-leaf runs, leaf {lo}-{hi}, NPR-B fragments on first half, 21 orders", sub)
    S.RHO = None
    clients, truth, events = S.synth()
    leaves = {n: set(v["members"]) for n, v in truth.items() if v["level"] == "leaf"}
    evn = [norm(e) for e in events]
    R = {json.loads(x)["event"]: json.loads(x) for x in (INC / "synth-groups-npr-b.jsonl").read_text().splitlines()
         if '"members"' in x}
    for t0 in (100, 300):
        sf = []
        for g in (frozenset(x) for x in R[t0]["members"]):
            hit = [n for n, m in leaves.items() if g & m]
            if len(hit) != 1 or g == leaves[hit[0]]:
                continue
            rest = sorted(leaves[hit[0]] - g)
            if len(g) >= 2 and len(rest) >= 2:
                sf.append(run_split(sorted(g), rest, evn[t0:700]))
        summarise(L, f"false: synthetic rho 0.4, NPR-B fragments at event {t0}, evidence on events {t0 + 1}-700", sf)
    (HERE / "precheck.md").open("a").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__" and sys.argv[1:] == ["heldout"]:
    heldout()
