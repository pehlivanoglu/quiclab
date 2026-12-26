#!/usr/bin/env python3
"""FlowMate (Younis & Fahmy, ICNP 2002 / journal) with Rubenstein's delay-corr comparison test (ToN 2002) as an offline
grouping baseline. FM-C = conference paper, FM-J = journal paper, RU = Rubenstein. Offline, one publisher per run.

    .venv/bin/python evaluation/baselines/flowmate/flowmate.py .runs/<campaign>/<run> [...]

Input: publishers/<pub>/<client>-acks.csv (send time and one-way delay per ACK).
Output: <run>/baselines/flowmate.csv with t_s (window start, run time), window_s, client, label. Clients with the same
label in one window form one group; a client without enough samples gets a label of its own.
"""
from __future__ import annotations

import argparse
import csv
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

K, M, DMAX = 10, 20, 6.0          # k >= 10 usable samples, M = 2k per interval, d_max = 6 s (FM-C 3.5, 4.2)
SINGLE = 1_000_000                 # singleton label base, as the SBD label files


# ── Pearson from running sums (FM-J IV-F) ───────────────────────────────────

class Stat:
    __slots__ = ("n", "sx", "sy", "sxy", "sxx", "syy")

    def __init__(self):
        self.n = 0
        self.sx = self.sy = self.sxy = self.sxx = self.syy = 0.0

    def add(self, x: np.ndarray, y: np.ndarray) -> None:
        if len(x):
            self.n += len(x)
            self.sx += float(x.sum()); self.sy += float(y.sum())
            self.sxy += float((x * y).sum()); self.sxx += float((x * x).sum()); self.syy += float((y * y).sum())

    def r(self) -> float:
        if self.n < 2:
            return math.nan
        vx = self.sxx - self.sx * self.sx / self.n
        vy = self.syy - self.sy * self.sy / self.n
        if vx <= 0 or vy <= 0:
            return math.nan
        return (self.sxy - self.sx * self.sy / self.n) / math.sqrt(vx * vy)


# ── sample pairs of one test (RU eqs. 6-7, FM-C 3.4) ────────────────────────

def pairs(sr, dr, sc, dc):
    """r = representative (RU f1), c = candidate (RU f2); s = send times, d = delays, one interval.
    Returns (Mx x, Mx y, Ma x, Ma y)."""
    s = np.concatenate([sr, sc])
    fl = np.concatenate([np.zeros(len(sr), np.int8), np.ones(len(sc), np.int8)])
    d = np.concatenate([dr, dc])
    o = np.argsort(s, kind="stable")
    s, fl, d = s[o], fl[o], d[o]
    t = float(np.mean(np.diff(s))) if len(s) > 1 else 0.0
    ci = np.flatnonzero(fl == 1)
    valid = np.zeros(len(s), bool)
    if len(ci):
        g = np.diff(s[ci], prepend=-np.inf)
        valid[ci[g > t]] = True
    vc = np.flatnonzero(valid)
    max_, may = d[vc[:-1]], d[vc[1:]]
    j = np.flatnonzero((fl[:-1] == 0) & valid[1:])
    return d[j], d[j + 1], max_, may


# ── partitioning (FM-J Fig. 3 + re-organize) ────────────────────────────────

def partition(flows, test, reorganize=True):
    """flows: eligible flows in fixed order; test(rep, cand) -> (yes, Mx). Returns list of groups, rep first."""
    groups: list[list] = []
    for f in flows:
        if not groups:
            groups.append([f])
            continue
        best, bmx = None, -math.inf
        for gi, g in enumerate(groups):
            ok, mx = test(g[0], f)
            if ok and mx > bmx:
                best, bmx = gi, mx
        if best is not None:
            groups[best].append(f)
            continue
        groups.append([f])
        if reorganize:
            n = f
            for g in groups[:-1]:
                for m in list(g[1:]):
                    ok, mx = test(n, m)
                    if ok and mx > test(g[0], m)[1]:
                        g.remove(m)
                        groups[-1].append(m)
    return groups


class FlowMate:
    def __init__(self, order, reorganize=True):
        self.order = list(order)
        self.reorg = reorganize
        self.st: dict[tuple, tuple[Stat, Stat]] = {}

    def tick(self, cur: dict):
        """cur: flow -> (send times, delays) of this interval, sorted by send time. Returns (groups, eligible)."""
        elig = [f for f in self.order if f in cur and len(cur[f][0]) >= M]
        es = set(elig)
        done = set()
        for (r, c), (sx, sa) in self.st.items():           # history of tested pairs: updated with the new samples
            if r in es and c in es:
                a, b, x, y = pairs(*cur[r], *cur[c])
                sx.add(a, b); sa.add(x, y)
                done.add((r, c))
        memo = {}

        def test(r, c):
            if (r, c) not in memo:
                if (r, c) not in self.st:                    # first test of this pair: history starts now
                    sx, sa = Stat(), Stat()
                    a, b, x, y = pairs(*cur[r], *cur[c])
                    sx.add(a, b); sa.add(x, y)
                    self.st[(r, c)] = (sx, sa)
                sx, sa = self.st[(r, c)]
                mx, ma = sx.r(), sa.r()
                ok = sx.n >= K and sa.n >= K and not math.isnan(mx) and not math.isnan(ma) and mx > ma
                memo[(r, c)] = (ok, mx if not math.isnan(mx) else -math.inf)
            return memo[(r, c)]
        return partition(elig, test, self.reorg), elig


def labels_of(groups, flows):
    lab = {}
    for gi, g in enumerate(groups):
        for f in g:
            lab[f] = gi
    for i, f in enumerate(flows):
        lab.setdefault(f, SINGLE + i)
    return [[f, lab[f]] for f in flows]


# ── one run: input and windows ──────────────────────────────────────────────

def _csv(f: Path, cols):
    if f.suffix == ".zst":
        import io
        import subprocess
        raw = subprocess.run(["zstd", "-dc", str(f)], capture_output=True, check=True).stdout
        return pd.read_csv(io.BytesIO(raw), usecols=cols)
    return pd.read_csv(f, usecols=cols)


def load(rd: Path):
    """per-ACK forward OWD per flow, run clock (events.csv epoch, as evaluation/baselines/run_reader.Run); plain or .zst (simulation) files"""
    evf = rd / "events.csv" if (rd / "events.csv").exists() else rd / "events.csv.zst"
    ev = _csv(evf, ["event", "applied_mono_ns", "applied_s"]).head(1)
    assert ev.event[0] == "epoch", f"{rd}: events.csv must start with epoch"
    epoch = int(ev.applied_mono_ns[0]) - round(float(ev.applied_s[0]) * 1e9)
    pubs = [p for p in (rd / "publishers").iterdir() if p.is_dir()]
    assert len(pubs) == 1, f"{rd}: {len(pubs)} publishers (inverted-Y needs one)"
    data = {}
    for f in sorted(pubs[0].glob("*-acks.csv*")):
        a = _csv(f, ["mono_us", "sent_mono_us", "owd_us"]).dropna()
        a = a[(a.owd_us > 0) & (a.sent_mono_us > 0)].drop_duplicates("sent_mono_us")
        s = (a.sent_mono_us.to_numpy(float) * 1000 - epoch) / 1e9
        r = (a.mono_us.to_numpy(float) * 1000 - epoch) / 1e9
        data[f.name.split("-acks.csv")[0]] = (s, a.owd_us.to_numpy(float) / 1000, r)
    dur = 0.0
    if (rd / "scenario.yaml").exists():
        import yaml
        dur = float(yaml.safe_load((rd / "scenario.yaml").read_text())["duration_s"])
    return data, dur


def windows(data, duration, reorganize=True):
    flows = sorted(data)
    fm = FlowMate(flows, reorganize)
    out, stats = [], {"ticks": 0, "eligible": [], "groups": [], "tick_ms": [], "pairs": []}
    tend = max(duration, max((v[2].max() for v in data.values() if len(v[2])), default=0))
    m = 1
    while m * DMAX <= tend + 1e-9:
        a, b = (m - 1) * DMAX, m * DMAX
        cur = {}
        for f, (s, d, r) in data.items():
            k = (r > a) & (r <= b)
            o = np.argsort(s[k], kind="stable")
            cur[f] = (s[k][o], d[k][o])
        t_ = time.perf_counter()
        groups, elig = fm.tick(cur)
        stats["tick_ms"].append(1000 * (time.perf_counter() - t_))
        stats["pairs"].append(len(fm.st))
        out.append([round(a, 3), DMAX, labels_of(groups, flows)])
        stats["ticks"] += 1
        stats["eligible"].append(len(elig))
        stats["groups"].append(len(groups))
        m += 1
    return out, stats


def accuracy_index(out_groups, true_groups, n):
    """FM-J eq. 2: out_groups / true_groups are lists of sets over the same n flows."""
    nfs, cnt = 0, [0] * len(true_groups)
    for g in out_groups:
        ov = [len(g & t) for t in true_groups]
        j = int(np.argmax(ov))
        nfs += len(g) - ov[j]
        cnt[j] += 1
    return 1 - nfs / n - sum(max(c - 1, 0) for c in cnt) / n


def write(run: Path) -> Path:
    data, duration = load(run)
    wins, _ = windows(data, duration)
    out = run / "baselines" / "flowmate.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t_s", "window_s", "client", "label"])
        w.writerows([t, d, c, lb] for t, d, labels in wins for c, lb in labels)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+", type=Path)
    for run in ap.parse_args().runs:
        print(write(run))


if __name__ == "__main__":
    main()
