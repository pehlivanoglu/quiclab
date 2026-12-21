#!/usr/bin/env python3
"""Corrected SBD baselines (user 2026-11-29 "duzelt"): RFC 8382 as written, and Hayes et al. (ToN 2020) dcSBD with
its step back. New rows next to the old ones; the vendored FlowBot code (baselines/sbd/) is not changed. Read only
on run folders (folder state checked), labels kept in S2B/sbdfix-labels.jsonl.

    sbdfix.py [--jobs N] [--only a,b]    -> S2B/sbdfix-labels.jsonl  {"run", "windows": {"rfc8382": [...], "hayes": [...]}}
Window form as the other baselines: [t_start, 0.35, [[client, label], ...]].

Input (per client, sender side, scenario 1 of RFC 8382 3.1.1):
  OWD   publishers/<pub>/<client>-owd.csv: per 5 ms bin, packets_timed and owd_mean_us. A bin is taken as
        packets_timed samples at owd_mean_us (per-packet OWD is not logged; bins without a timed packet add nothing,
        no sample-and-hold).
  loss  acks.csv newly_lost (lost packets declared in the interval) / pkts.csv rows (packets sent in the interval).
Intervals T = 0.35 s from the first 5 ms grid point where every client has OWD data (as scripts/sbd_baselines.py).

Statistics (RFC 8382 3.2 with the 4.1 / 4.2 enhancements; constants RFC 2.2):
  T 0.35 s, N 50, M 30, F 20, c_s 0.1, c_h 0.3, p_v 0.7, p_f 0.1, p_mad 0.1, p_s 0.15, p_d 0.1.
  p_l: the RFC gives no value; 0.05 is kept from the FlowBot code (declared, not chosen here).
  mean_delay = mean of the last M interval means E_T, the current one excluded (RFC 3.2.2).
  skew_base_T = sum over samples of +1 (OWD < mean_delay) / -1 (OWD > mean_delay).
  var_base_T = sum |OWD - E_T(previous T)| (RFC 3.2.3); NaN when the flow is not transiting a bottleneck (4.2).
  skew_est, var_est: piecewise linear weighted moving average over M, most recent F flat with weight M-F+1, then
  M-F .. 1 (RFC 4.1.1 / 4.1.2); NaN var_base records left out of numerator and denominator (4.2, reading).
  freq_est = significant crossings of mean_delay by E_T beyond p_v * var_est, recorded only for bottlenecked flows
  (4.2), over the last N intervals / N (3.2.4).
  pkt_loss = lost / sent packets over the last N intervals, the current one included (3.2.5), causal.
  An interval with no timed sample: no E_T, skew_base_T = var_base_T = 0, numsamp 0.
Bottleneck test (3.3.1 step 1): skew_est < c_s or (skew_est < c_h and PB) or pkt_loss > p_l.

rfc8382: grouping 3.3.1 steps 2-5, each step subdividing the groups of the previous one: sorted freq_est, split where
  the consecutive difference >= p_f; sorted var_est (highest first), split where diff >= p_mad x the higher value;
  sorted skew_est, split where diff >= p_s; for a group whose highest pkt_loss > p_l, sorted pkt_loss, split where
  diff >= p_d x the higher value (reading of "when packet loss is high enough"). Decisions from interval 2 M
  (3.3.2 recommendation: 21 s).
hayes: the same statistics except two points of Hayes's equations (paper p.3): the mean for skew_base includes the
  interval just completed, and var_base uses the mean of the same interval. Clustering = Algorithm 2 (paper p.4-5):
  graph of the bottlenecked flows on (skew_est, var_est, freq_est, pkt_loss), unscaled, distance = Euclidean, edge
  weight 1 / distance^2; warm start from the previous interval's classes; one step back: in every class with >= 2
  members the flow furthest from its closest class member gets a new class when that distance > FAR; then 2 forward
  passes, each flow adopting the class of its closest other flow when that distance <= NEAR, flows separated in this
  interval last, the others in client order (deterministic). FAR = NEAR = 0.6: Hayes gives no number; 0.6 is the
  FlowBot code's cut-off for its dcSBD (declared, not chosen here). Non-bottlenecked flows get a class of their own.
  Decisions from interval M (M T = 10.5 s, paper p.3).
"""
from __future__ import annotations

import json
import math
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
Q = HERE.parents[2]
sys.path[:0] = [str(Q / "scripts"), str(Q / "reports"), str(Q / "reports" / "k5-contrib-2026-11-19")]
OUT = HERE / "sbdfix-labels.jsonl"

T, N, M, F = 0.35, 50, 30, 20
C_S, C_H, P_V, P_F, P_MAD, P_S, P_D, P_L = 0.1, 0.3, 0.7, 0.1, 0.1, 0.15, 0.1, 0.05
FAR = NEAR = 0.6
GRID = 0.005


def weights():
    return np.array([M - F + 1] * F + list(range(M - F, 0, -1)), dtype=float)   # most recent first


W = weights()


def load(run_dir):
    import det_eval as d
    run = d.Run(run_dir)
    pub = run_dir / "publishers" / run.pub
    flows = {}
    for sid in sorted(run.subs):
        o = pd.read_csv(pub / f"{sid}-owd.csv", usecols=["bin_mono_us", "packets_timed", "owd_mean_us"])
        o = o[o.packets_timed > 0]
        t = np.array([run.t_mono_us(u) for u in o.bin_mono_us.to_numpy()])
        a = pd.read_csv(pub / f"{sid}-acks.csv", usecols=["mono_us", "newly_lost"])
        a = a[a.newly_lost > 0]
        tl = np.array([run.t_mono_us(u) for u in a.mono_us.to_numpy()])
        p = pd.read_csv(pub / f"{sid}-pkts.csv", usecols=["send_mono_us"])
        ts = np.array([run.t_mono_us(u) for u in p.send_mono_us.to_numpy()])
        flows[sid] = (t, o.packets_timed.to_numpy(dtype=float), o.owd_mean_us.to_numpy(dtype=float) / 1e6,
                      tl, a.newly_lost.to_numpy(dtype=float), ts)
    start = max(f[0].min() for f in flows.values() if len(f[0]))
    end = min(f[0].max() for f in flows.values() if len(f[0]))
    t0 = math.ceil(start / GRID - 1e-9) * GRID
    K = int((end - t0) // T)
    return flows, round(t0, 6), K


def per_interval(f, t0, K):
    """per interval: list of (owd, n) samples, lost, sent"""
    t, n, owd, tl, nl, ts = f
    k = np.floor((t - t0) / T).astype(int)
    S = [[] for _ in range(K)]
    for kk, x, w in zip(k, owd, n):
        if 0 <= kk < K:
            S[kk].append((x, w))
    lost = np.zeros(K)
    kl = np.floor((tl - t0) / T).astype(int)
    for kk, v in zip(kl, nl):
        if 0 <= kk < K:
            lost[kk] += v
    sent = np.bincount(np.clip(np.floor((ts - t0) / T).astype(int), -1, K)[(ts >= t0) & (ts < t0 + K * T)] if len(ts) else
                       np.zeros(0, int), minlength=K)[:K].astype(float)
    return S, lost, sent


class Flow:
    """RFC 8382 statistics, one flow; hayes=True uses Hayes's mean conventions (see module doc)."""

    def __init__(self, hayes):
        self.hayes = hayes
        self.means = []          # E_T history (valid intervals)
        self.skew_b, self.var_b, self.ns, self.nsv = [], [], [], []   # most recent last
        self.cross = []
        self.xh = None
        self.prev_mean = None
        self.lost, self.sent = [], []
        self.pb = False

    def step(self, samples, lost, sent):
        n = sum(w for _, w in samples)
        et = sum(x * w for x, w in samples) / n if n else None
        if self.hayes:
            hist = (self.means + ([et] if et is not None else []))[-M:]
        else:
            hist = self.means[-M:]
        md = float(np.mean(hist)) if hist else None
        sb = sum(w * (1 if x < md else -1 if x > md else 0) for x, w in samples) if md is not None else 0.0
        ref = et if self.hayes else self.prev_mean
        vb = sum(w * abs(x - ref) for x, w in samples) if (ref is not None and n) else 0.0
        self.skew_b.append(sb)
        self.ns.append(n)
        self.lost.append(lost)
        self.sent.append(sent)
        sk = self._wma(self.skew_b, self.ns)
        ls, ss = sum(self.lost[-N:]), sum(self.sent[-N:])
        pl = ls / ss if ss else 0.0
        btnk = (sk is not None and (sk < C_S or (sk < C_H and self.pb))) or pl > P_L
        self.pb = btnk
        self.var_b.append(vb if btnk else float("nan"))
        self.nsv.append(n)
        ve = self._wma(self.var_b, self.nsv, nan=True)
        x = 0
        if btnk and et is not None and md is not None and ve is not None:
            th = P_V * ve
            if et < md - th and self.xh in (None, 1):
                x, self.xh = 1, -1
            elif et > md + th and self.xh in (None, -1):
                x, self.xh = 1, 1
        self.cross.append(x)
        fe = sum(self.cross[-N:]) / N
        if et is not None:
            self.means.append(et)
            self.prev_mean = et
        return {"skew": sk, "var": ve, "freq": fe, "loss": pl, "btnk": btnk}

    @staticmethod
    def _wma(vals, ns, nan=False):
        v = np.array(vals[-M:][::-1], dtype=float)
        c = np.array(ns[-M:][::-1], dtype=float)
        w = W[:len(v)]
        if nan:
            ok = ~np.isnan(v)
            v, c, w = v[ok], c[ok], w[ok]
        den = float((w * c).sum())
        return float((w * v).sum() / den) if den > 0 else None


def split_sorted(g, key, thr, reverse=True):
    s = sorted(g, key=key, reverse=reverse)
    out, cur = [], [s[0]]
    for a, b in zip(s, s[1:]):
        ka, kb = key(a), key(b)
        if abs(ka - kb) >= thr(max(ka, kb)):
            out.append(cur)
            cur = []
        cur.append(b)
    out.append(cur)
    return out


def rfc_groups(st, B):
    groups = [list(B)]
    for key, thr in ((lambda c: st[c]["freq"], lambda h: P_F), (lambda c: st[c]["var"] or 0.0, lambda h: P_MAD * h),
                     (lambda c: st[c]["skew"], lambda h: P_S)):
        groups = [p for g in groups for p in split_sorted(g, key, thr)]
    out = []
    for g in groups:
        if max(st[c]["loss"] for c in g) > P_L:
            out += split_sorted(g, lambda c: st[c]["loss"], lambda h: P_D * h)
        else:
            out.append(g)
    return out


class Hayes:
    def __init__(self, clients):
        self.cls = {}
        self.next = 0
        self.clients = clients

    def new(self):
        self.next += 1
        return self.next

    def step(self, st, B):
        vec = {c: np.array([st[c]["skew"], st[c]["var"] or 0.0, st[c]["freq"], st[c]["loss"]]) for c in B}
        dist = lambda a, b: float(np.linalg.norm(vec[a] - vec[b]))  # noqa: E731
        for c in B:
            if c not in self.cls:
                self.cls[c] = self.new()
        separated = set()
        by = {}
        for c in B:
            by.setdefault(self.cls[c], []).append(c)
        for g in by.values():                                   # one step back
            if len(g) < 2:
                continue
            far = max(g, key=lambda c: min(dist(c, o) for o in g if o != c))
            if min(dist(far, o) for o in g if o != far) > FAR:
                self.cls[far] = self.new()
                separated.add(far)
        order = [c for c in self.clients if c in B and c not in separated] + [c for c in self.clients if c in separated]
        for _ in range(2):                                       # two steps forward
            for c in order:
                others = [o for o in B if o != c]
                if not others:
                    continue
                o = min(others, key=lambda o: (dist(c, o), self.clients.index(o)))
                if dist(c, o) <= NEAR:
                    self.cls[c] = self.cls[o]
        return dict(self.cls)


def run_one(run_dir):
    flows, t0, K = load(run_dir)
    clients = sorted(flows)
    data = {c: per_interval(flows[c], t0, K) for c in clients}
    out = {}
    for meth in ("rfc8382", "hayes"):
        hay = meth == "hayes"
        fl = {c: Flow(hay) for c in clients}
        H = Hayes(clients)
        wins = []
        start = M if hay else 2 * M
        for k in range(K):
            st = {c: fl[c].step(data[c][0][k], data[c][1][k], data[c][2][k]) for c in clients}
            B = [c for c in clients if st[c]["btnk"] and st[c]["skew"] is not None]
            if hay:
                for c in clients:
                    if c not in B:
                        H.cls.pop(c, None)
                cls = H.step(st, B) if B else {}
            if k + 1 < start:
                continue
            lab, nxt = {}, 0
            if B:
                if hay:
                    for c in B:
                        lab[c] = cls[c]
                else:
                    for i, g in enumerate(rfc_groups(st, B)):
                        for c in g:
                            lab[c] = i
                nxt = max(lab.values()) + 1
            labs = []
            for i, c in enumerate(clients):
                labs.append([c, int(lab[c]) if c in lab else int(10 ** 6 + i)])
            wins.append([round(t0 + k * T, 3), T, labs])
        out[meth] = wins
    return out


def worker(it):
    import k5_contrib as Kc
    from runpath import resolve
    t = time.time()
    try:
        rd = resolve(it["path"])
        before = Kc.folder_state(rd)
        res = run_one(rd)
        if Kc.folder_state(rd) != before:
            raise RuntimeError(f"run folder changed: {rd}")
        return {"run": it["run"], "windows": res, "wall_s": round(time.time() - t, 2)}
    except Exception as ex:  # noqa: BLE001
        import traceback
        return {"run": it["run"], "error": repr(ex), "tb": traceback.format_exc()[-2000:]}


def items():
    sys.path.insert(0, str(HERE))
    import s2b
    out = []
    for kind, (s, det, run, cache, path) in s2b.items():
        if kind == "emu":
            out.append({"run": run, "path": path, "set": s})
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    jobs = int(a[a.index("--jobs") + 1]) if "--jobs" in a else 1
    its = items()
    if "--only" in a:
        keep = set(a[a.index("--only") + 1].split(","))
        its = [i for i in its if i["run"] in keep]
    out = HERE / ("sbdfix-test.jsonl" if "--only" in a else "sbdfix-labels.jsonl")
    print(len(its), "runs", flush=True)
    with Pool(jobs, maxtasksperchild=4) as p, out.open("w") as fh:
        for k, r in enumerate(p.imap_unordered(worker, its), 1):
            fh.write(json.dumps(r) + "\n")
            fh.flush()
            if k % 20 == 0 or "error" in r:
                print(k, r["run"], r.get("wall_s"), r.get("error", ""), flush=True)
