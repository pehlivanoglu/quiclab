"""GCC's alarms with a second condition: the delay must really be high (approved by the user, 28 December 2026).

GCC alarms when the delay grows, also when it goes back at once. Here an alarm of evaluation/detector/gcc.py counts only when,
at most WAIT_S later, the one-way delay has been at least RISE_MS above the lowest delay of the last LOWEST_S for HOLD_S. The
alarm then starts at that moment, not at GCC's, so the confirmation costs its time in the score. GCC itself is not changed.
Only packets whose ACK the sender has are used, at the time it has them.

RISE_MS was chosen on repetition 1 of the emulation (2026-12-27; 40 and 50 ms were tried as well): the results of that
repetition are not an independent test, those of the later repetitions and of the simulation are.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from evaluation.baselines.run_reader import Run
from evaluation.detector import gcc

RISE_MS = 30.0
HOLD_S = 0.1
LOWEST_S = 10.0
WAIT_S = 1.0
SHORTEST_S = 0.05        # an alarm that GCC ended before the confirmation is still on for this long


def rolling_min(t_us: np.ndarray, x: np.ndarray, window_s: float) -> np.ndarray:
    """The lowest value from window_s before each time up to it, both included"""
    return pd.Series(x, pd.TimedeltaIndex(t_us.astype("timedelta64[us]"))).rolling(pd.Timedelta(seconds=window_s), closed="both").min().to_numpy()


def confirm(packets: list[tuple[int, int, int, int]], first: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """packets: (send, arrival, size, known) as from gcc.packets; first: GCC's (on, off). All in whole us"""
    if not packets or not first:
        return []
    p = np.array(sorted(packets, key=lambda p: (p[3], p[1], p[0])), dtype=np.int64)
    known, delay_ms = p[:, 3], (p[:, 1] - p[:, 0]) / 1e3
    above = rolling_min(known, delay_ms - rolling_min(known, delay_ms, LOWEST_S), HOLD_S)
    high = known[above >= RISE_MS]
    out: list[tuple[int, int]] = []
    for on, off in first:
        i = np.searchsorted(high, on)
        if i < len(high) and high[i] <= on + WAIT_S * 1e6 and (not out or high[i] > out[-1][0]):      # two of GCC's may have one confirmation
            t = int(high[i])
            out.append((t, max(off, t + int(SHORTEST_S * 1e6))))
    return out


def alarms(run: Run, sid: str) -> list[tuple[float, float]]:
    """(on, off) in run time (s)"""
    packets = gcc.packets(run, sid)
    return [(run.t_mono_us(a), run.t_mono_us(b)) for a, b in confirm(packets, gcc.episodes(gcc.detect(packets)))]
