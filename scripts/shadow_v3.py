#!/usr/bin/env python3
"""Detector v3 (adopted by the user 2026-11-27): the frozen Shadow v2 OWD detector without the backlog-growth signal F3.

    episodes(run) -> {flow: [(t_alarm, t_end, t_onset), ...]}     (same form as shadow_v2_frozen.episodes)

Everything except the fusion set is the frozen detector's (scripts/shadow_v2_frozen.py, unchanged):
  signals       F1 queueing delay, F2 slope (2 intervals), loss term (rate over the last 2 intervals, normalised, gated on z(F1) >= 1, positive
                part capped at G/4 per excursion); F3 (backlog growth) removed from the sum
  statistics    the OWD floors (F1, F2, F4 1 ms; loss 0.001) and calm statistics (FROZEN["OWD"])
  hold rule     unchanged (no decay while z(F1) >= 1 or z(F4) >= 1 or a loss within T_clear)
  level         G = 67.7 (the frozen OWD G_ref, unchanged): on at score g / 2G >= 0.25, off below 0.125 for T_clear
This is R2's ablation "abl:no-F3" at the frozen G_ref (reports/detector-r2-2026-11-16/r2.py) and D3's V-A H1
(reports/paper-v1-2026-11-26/D3/). Tick files: shadow_v2_frozen.tick_files (callers may replace it to keep caches
outside a run folder, as the replay scripts do).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import det_eval as d  # noqa: E402
import shadow_v2_frozen as fz  # noqa: E402
import shadow_v2_step3 as s3  # noqa: E402
import shadow_v2_step5 as s5  # noqa: E402

NAME = "detector v3"
LABEL = "v3: fuse F1+F2+sL +hold gate:level+cap"
FUSION = ("sum", ("F1", "F2"))
GATE = ("level", True, True)       # gate kind, positive-loss cap G/4, hold also on recent loss
G_REF = fz.FROZEN["OWD"]["g_ref"]["v2"]   # 67.7, unchanged


def setup() -> None:
    """Frozen OWD floors / statistics into shadow_v2_step3's tables and the v3 label registered (this process only)."""
    fit = fz.FROZEN["OWD"]
    s3.FLOORS.clear()
    s3.FLOORS.update(fit["floors"])
    s3.FIXED_STATS.clear()
    s3.FIXED_STATS.update(fit["stats"])
    s3.LOSS[LABEL] = ("fuse", FUSION)
    s3.GATE[LABEL] = GATE
    s3.HOLD.add(LABEL)


def run_flow(df, g_ref: float = G_REF) -> dict:
    setup()
    return s3.run_cusum(df, LABEL, g_ref, False)


def episodes(run: d.Run, g_ref: float = G_REF) -> dict[str, list[tuple[float, float, float]]]:
    """(alarm time, end, onset = last tick with g = 0 before the alarm) per flow, OWD mode."""
    setup()
    return {s: s5.on_spans(s3.run_cusum(s3.load_flow(f), LABEL, g_ref, False), s3.THETA_ON)
            for s, f in fz.tick_files(run, "OWD").items()}
