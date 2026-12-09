"""Measured congestion events of a stage C C5 run (user 2026-11-23: report per scored run the events per minute, the
gaps between events p10 / p50 / p90 and the share of events with a single leaf congested). Read only.

    c5_measure.py <run_dir> [<run_dir> ...]   -> one JSON line per run

Truth: GT1 standing-queue episodes (truth/gt1.csv, plain or .zst; as scored by stage C). A congestion event = the
union of GT1 episodes over all hops, episodes closer than MERGE_S joined; its leaves = the leaf hops (r2->switch-lXX)
with an episode inside it. Events per minute over the run after warm-up (WARMUP_S); gaps = next event start - event
end. The up link (r1->r2) is reported separately (by design it should have none). Planned numbers from
grouping/windows.json of the plan, for comparison.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

MERGE_S, WARMUP_S = 1.0, 15.0


def read_csv(p: Path) -> pd.DataFrame:
    if p.exists():
        return pd.read_csv(p)
    z = p.with_name(p.name + ".zst")
    return pd.read_csv(io.BytesIO(subprocess.run(["zstd", "-dc", str(z)], check=True, capture_output=True).stdout))


def events(iv: list[tuple[float, float, str]]) -> list[tuple[float, float, set]]:
    out: list[list] = []
    for a, b, x in sorted(iv):
        if out and a <= out[-1][1] + MERGE_S:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2].add(x)
        else:
            out.append([a, b, {x}])
    return [(a, b, s) for a, b, s in out]


def summary(ev: list[tuple[float, float, set]], dur: float) -> dict:
    gaps = [b[0] - a[1] for a, b in zip(ev, ev[1:])]
    p = np.percentile(gaps, [10, 50, 90]).round(1).tolist() if gaps else [None] * 3
    return {"events": len(ev), "per_min": round(len(ev) / ((dur - WARMUP_S) / 60), 2),
            "gap_p10_p50_p90_s": p, "single_leaf_share": round(np.mean([len(s) == 1 for _, _, s in ev]), 3) if ev else None,
            "own_per_leaf": {x: sum(1 for *_, s in ev if s == {x}) for x in sorted({y for *_, s in ev for y in s})}}


def run(rd: Path) -> dict:
    rd = rd.resolve()
    plan = json.loads((rd / "v3-plan.json").read_text()) if (rd / "v3-plan.json").exists() else None
    meta = json.loads((rd / "sim" / "meta.json").read_text())
    pd_ = Path(meta["testbed_run"])
    plan = plan or json.loads((pd_ / "v3-plan.json").read_text())
    dur = float(plan["duration_s"])
    g = read_csv(rd / "truth" / "gt1.csv")
    leaf = g[g["hop"].str.startswith("r2->switch-")]
    up = g[g["hop"] == "r1->r2"]
    iv = [(r.start_s, r.end_s, r.hop.split("switch-")[1]) for r in leaf.itertuples()]
    win = json.loads((pd_ / "grouping" / "windows.json").read_text())
    planned = {}
    for w in win:
        planned.setdefault((w["start"], w["end"]), set()).add(w["target"])
    pl = [(a, b, s) for (a, b), s in sorted(planned.items())]
    # health-lite's 9_disconnects (written by the health-lite step, before the run is fully scored; 2026-11-23 fix:
    # sim/scored.json carries the health-lite line only once the whole chain is done)
    hl = read_csv(rd / "health-lite.csv").set_index("key")["value"]
    d9 = json.loads(hl["9_disconnects"])
    disc = f"{d9['disconnected']} of {d9['clients']}"
    return {"run": rd.name, "duration_s": dur, "disconnects": disc, "measured_gt1": summary(events(iv), dur),
            "up_link_gt1_episodes": int(len(up)), "planned": summary(pl, dur)}


if __name__ == "__main__":
    for a in sys.argv[1:]:
        print(json.dumps(run(Path(a))), flush=True)
