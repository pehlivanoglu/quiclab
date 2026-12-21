"""The frozen detector's queueing-delay signal F1 (OWD mode) per client, re-indexed by send tick, for the delay matrix
(user 2026-11-22, item A: the delay matrix uses the detector's own signal, not a per-tick mean).

F1 exactly as the detector computes it: OWD sample per ACK (owd_mode.owd_acks: owd_us + r0), ACKs with a sample and
min_rtt > 0 (shadow_v2_step1.ticks_for L70), tick k = ACK arrival tick (L78-80), min sample per tick (L83-84), held
for up to H_HOLD = 2 ticks without ACKs (L124), base = expanding minimum (L125-126), F1 = min - base (L127).
Re-indexed by send time as the simulation's qdelay-ticks.npz: Q[send tick of the sample that gave the tick's minimum]
= F1 (several ACK ticks mapping to one send tick: the smallest; FLAG). Held ticks carry no send tick and are dropped.
"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / "scripts")]


def f1_series(run, sid, T):
    """(F1 by ACK tick [n], send tick of each tick's minimum [n], n) following ticks_for; None if no samples."""
    import owd_mode
    import det_eval as d
    with tempfile.TemporaryDirectory() as tmp:
        p = owd_mode.owd_acks(run, sid, Path(tmp))
        a = pd.read_csv(p, usecols=lambda c: c in ("mono_us", "sent_mono_us", "rtt_us", "min_rtt_us"))
    a = a[a["rtt_us"].notna() & (a["min_rtt_us"] > 0)]
    if len(a) < 50:
        return None
    t_ack = (a["mono_us"].to_numpy() * 1000 - run.epoch_mono_ns) / 1e9
    o = np.argsort(t_ack, kind="stable")
    a, t_ack = a.iloc[o], t_ack[o]
    t_snd = (a["sent_mono_us"].to_numpy() * 1000 - run.epoch_mono_ns) / 1e9
    end = run.duration - d.SHUTDOWN_S
    edges = np.arange(0.0, end + T, T)
    n = len(edges) - 1
    k_ack = np.clip(np.searchsorted(edges, t_ack, side="right") - 1, 0, n - 1)
    rtt = a["rtt_us"].to_numpy(dtype=float) / 1000
    mn = np.full(n, np.nan)
    np.fmin.at(mn, k_ack, rtt)
    # send tick of the sample that gave each tick's minimum
    order = np.lexsort((rtt, k_ack))                 # by tick, then value
    first = np.r_[True, k_ack[order][1:] != k_ack[order][:-1]]
    sk = np.full(n, -1)
    sk[k_ack[order][first]] = np.floor(t_snd[order][first] / T).astype(int)
    src = pd.Series(mn).ffill(limit=2).to_numpy()
    base = np.fmin.accumulate(np.where(np.isnan(src), np.inf, src))
    base = np.where(np.isinf(base), np.nan, base)
    F1 = src - base
    return F1, sk, n


def send_indexed(run, sid, nt, T):
    r = f1_series(run, sid, T)
    if r is None:
        return None
    F1, sk, n = r
    Q = np.full(nt, np.inf)
    ok = ~np.isnan(F1) & (sk >= 0) & (sk < nt)
    np.minimum.at(Q, sk[ok], F1[ok])
    Q[np.isinf(Q)] = np.nan
    return Q
