"""Is a finished run a sound recording? (user, 2026-12-24)

Checks the test host, never a result: sending pauses (every client silent together), lost tracer events, a tracer that did not run, a full memory area.
In the 2026-12-21 campaign slow disk writes caused the first two in 223 of 250 and 3 of 250 runs, and nothing reported the pauses.
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

PAUSE_S = 0.15       # the longest silence in the 83 runs of the 2026-12-01 K7 campaign was 0.047 s
WARMUP_S = 5.0       # clients are still starting


def send_times(run_dir: Path) -> tuple[np.ndarray, float]:
    """(sorted send times of all clients' packets, end of the scenario), seconds since the run epoch"""
    import pandas as pd
    with (run_dir / "events.csv").open() as f:
        at = {e["event"]: int(e["applied_mono_ns"]) / 1e3 for e in csv.DictReader(f) if e["event"] in ("epoch", "end")}
    files = sorted((run_dir / "publishers").glob("*/*-pkts.*"))
    if not files:
        raise FileNotFoundError(f"{run_dir}: no sender packet log")
    c = ["send_mono_us"]
    t = np.concatenate([(pd.read_parquet(p, columns=c) if p.suffix == ".parquet" else pd.read_csv(p, usecols=c))
                       .send_mono_us.to_numpy(float) for p in files])
    return (np.sort(t) - at["epoch"]) / 1e6, (at["end"] - at["epoch"]) / 1e6


def pauses(t: np.ndarray, lo: float, hi: float) -> list[tuple[float, float]]:
    """(last packet before, first packet after) of every silence longer than PAUSE_S"""
    t = t[(t >= lo) & (t <= hi)]
    return [(float(t[i]), float(t[i + 1])) for i in np.flatnonzero(np.diff(t) > PAUSE_S)]


def fault(run_dir: Path) -> str:
    """"" for a sound recording, else what is wrong with it. A check that cannot be made is a fault too."""
    try:
        with (run_dir / "gtq-health.csv").open() as f:
            health = {r[0]: r[1] for r in csv.reader(f) if len(r) > 1}
        why = []
        if health.get("tracer_started") != "1" or health.get("tracer_stopped_clean") != "1":
            why.append("the router tracer did not run cleanly")
        if health.get("lost_events") != "0":
            why.append(f"{health.get('lost_events')} tracer events lost")
        if "memory area" in health.get("invalid_reasons", ""):
            why.append("the memory area for the run's files was full")
        t, end = send_times(run_dir)
        p = pauses(t, WARMUP_S, end)
        if p:
            why.append(f"{len(p)} sending pause(s), longest {max(b - a for a, b in p):.2f} s")
        return "; ".join(why)
    except Exception as e:  # noqa: BLE001  one unreadable run must not end the campaign; three in a row do
        return f"recording check failed: {e!r}"
