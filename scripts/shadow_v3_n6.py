#!/usr/bin/env python3
"""Detector v3 at n = 6 (frozen by the user 2026-11-29, notes FREEZE-6 and 'answer to D5').

    episodes(run) -> {flow: [(t_alarm, t_end, t_onset), ...]}     (same form as shadow_v3.episodes)

Identical to scripts/shadow_v3.py (signals, statistics, gate, cap 2G, loss cap G/4, hold rule, on / off levels as
ratios of G) except for two values:
  level      G = 72 in the code scale (h = G / 4 = 18 in the paper scale, h = 3 n with n = 6 intervals, G = 12 n);
             shadow_v3 uses 67.7.
  interval   a fixed tick of 0.033 s at every frame rate (shadow_v3: round(1 / fps, 3)); empty ticks keep the existing
             step-1 rule (min RTT and P_min carried for H_HOLD = 2 ticks, then no-data). At 30 fps round(1/30, 3) =
             0.033, so the tick files are the frozen ones and the spans equal shadow_v3.episodes(run, g_ref=72).
Tick files: tick_files(run) returns the frozen OWD tick files where the frame interval is 0.033 s, otherwise builds
<run>/shadow-v2/ticks-33ms-owd from the OWD per-ACK dump (as shadow_v2_frozen.tick_files does for its own folder).
Callers that must not write into a run folder replace tick_files (as the replay scripts replace
shadow_v2_frozen.tick_files).
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import det_eval as d  # noqa: E402
import owd_mode  # noqa: E402
import shadow_v2_frozen as fz  # noqa: E402
import shadow_v2_step1 as s1  # noqa: E402
import shadow_v2_step3 as s3  # noqa: E402
import shadow_v2_step5 as s5  # noqa: E402
import shadow_v3 as V3  # noqa: E402

NAME = "detector v3, n = 6, fixed 33 ms interval"
LABEL, FUSION, GATE = V3.LABEL, V3.FUSION, V3.GATE
N_INTERVALS = 6
G_REF = 12.0 * N_INTERVALS        # 72 (code scale); paper h = 3 n = 18
TICK_S = 0.033
setup = V3.setup


def tick_files(run: d.Run) -> dict[str, Path]:
    """OWD tick files at TICK_S for every flow."""
    if abs(s1.tick_s(run) - TICK_S) < 1e-9:
        return fz.tick_files(run, "OWD")
    out = run.path / "shadow-v2" / "ticks-33ms-owd"
    files = {s: out / f"{s}.csv" for s in run.subs}
    if all(f.exists() for f in files.values()):
        return files
    dump = run.path / "shadow-v2" / "v1-samples-owd"
    if not all((dump / f"{s}.csv").exists() for s in run.subs):
        with tempfile.TemporaryDirectory() as tmp:
            acks = {s: owd_mode.owd_acks(run, s, Path(tmp)) for s in run.subs}
            d.replay(run, d.TUNED, samples_to=dump, acks=acks, grouping="none")
    out.mkdir(parents=True, exist_ok=True)
    for s, f in files.items():
        rate = run.topology["subscribers"][s]["rate_kbps"] * 1000
        s1.ticks_for(run, s, dump, np.zeros(1, dtype=int), rate, TICK_S).to_csv(f, index=False)
    return files


def run_flow(df, g_ref: float = G_REF) -> dict:
    setup()
    return s3.run_cusum(df, LABEL, g_ref, False)


def episodes(run: d.Run, g_ref: float = G_REF) -> dict[str, list[tuple[float, float, float]]]:
    """(alarm time, end, onset = last tick with g = 0 before the alarm) per flow, OWD mode."""
    setup()
    return {s: s5.on_spans(s3.run_cusum(s3.load_flow(f), LABEL, g_ref, False), s3.THETA_ON)
            for s, f in tick_files(run).items()}
