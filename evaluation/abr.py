"""What the bitrate adaptation did in the runs of a campaign (docs/design/abr.md, section 9).

    .venv/bin/python -m evaluation.abr .runs/<campaign>

Writes <campaign>/evaluation/abr-clients.csv (one row per client), abr.csv (mean over the clients, per controller and mode) and
abr-recovery.csv (per planned congestion and client: how long after its end the client was back at the quality it had before), and
prints a summary. For the suites `abr` and `abr-sim` it also says for every client whether it did what the test asks.
Measured from START_S after a client's first frame to END_S before its last one.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from evaluation.truth import common as C
from quiclab import abr_log
from quiclab.config.schema import load_topology
from quiclab.runtime import run_finished

START_S, END_S = 3.0, 2.0        # the controller is still speeding up; the last frames are still on their way
TOO_LATE_US = 600_000            # the latency target of the ground truth (its section 4.9)
AFTER_UP_S = 3.0                 # a congestion that starts so soon after an UP is marked `after_up`
MEASURES = ("late_share", "mean_kbps", "changes_min", "skips_min", "failed_ups_min", "congestions_h", "after_up_h")
CLIENT = ("run_id", "client_id", "cc", "mode", "top_kbps", "seconds", *MEASURES, "verdict")


RECOVERY = ("run_id", "event", "client_id", "cc", "end_s", "before_kbps", "recovered_s", "next_event_s", "in_time")


def zero_us(run: Path) -> float:
    """Run time 0 on the wall clock"""
    e = pd.read_csv(run / "events.csv").iloc[0]
    return float(e.applied_unix_ns) / 1e3 - float(e.applied_s) * 1e6


def boundaries(run: Path, publisher: str, sid: str, zero: float) -> pd.DataFrame:
    b = abr_log.boundaries(run / "publishers" / publisher, sid)
    return b.assign(t=(b.t_us - zero) / 1e6)


def after_up(run: Path, episodes: list[dict]) -> list[bool]:
    """Which of these congestions (client_id, t_onset) start within AFTER_UP_S after their client went up. The sender itself may have caused them"""
    topo, zero, ups = load_topology(run / "topology.yaml"), zero_us(run), {}
    out = []
    for e in episodes:
        c = e["client_id"]
        if c not in ups:
            path = run / "publishers" / topo.subscribers[c].connects_to / f"{c}-abr.csv"
            b = boundaries(run, topo.subscribers[c].connects_to, c, zero) if path.exists() else None      # runs before 26 December 2026
            ups[c] = b.t[b.action == "UP"].to_numpy(float) if b is not None else np.empty(0)
        since = float(e["t_onset"]) - ups[c]
        out.append(bool(((since >= 0) & (since <= AFTER_UP_S)).any()))
    return out


def client_rows(run: Path) -> list[dict]:
    topo, zero = load_topology(run / "topology.yaml"), zero_us(run)
    episodes = pd.read_csv(run / "truth" / "congestion.csv").to_dict("records")
    marked = after_up(run, episodes)
    plan = run.parent / "_gen" / f"{run.name}-plan.json"
    info = json.loads(plan.read_text())["run"] if plan.exists() else {}
    rows = []
    for sid, sub in topo.subscribers.items():
        server = topo.publishers[sub.connects_to]
        f = abr_log.frames(run / "publishers" / sub.connects_to, sid)
        got = pd.read_csv(run / "clients" / f"{sid}-frames.csv", usecols=["index", "recv_us"]).drop_duplicates("index").set_index("index").recv_us
        a, b = f.ready_us.iloc[0] + START_S * 1e6, f.ready_us.iloc[-1] - END_S * 1e6
        f = f[f.ready_us.between(a, b)]
        latency = got.reindex(f.index) - f.ready_us
        all_steps = boundaries(run, sub.connects_to, sid, zero)
        steps = all_steps[all_steps.t_us.between(a, b)]
        minutes = (b - a) / 60e6
        mine = [(e, m) for e, m in zip(episodes, marked) if e["client_id"] == sid]
        rows.append({"run_id": run.name, "client_id": sid, "cc": server.cc_algo, "mode": server.abr.mode, "top_kbps": sub.rate_kbps,
                     "seconds": minutes * 60, "late_share": float((~(latency <= TOO_LATE_US)).mean()), "mean_kbps": f.rate_kbps.mean(),
                     "changes_min": (steps.old_kbps != steps.new_kbps).sum() / minutes, "skips_min": steps.skip.sum() / minutes,
                     "failed_ups_min": (steps.action == "FAILED_UP").sum() / minutes, "congestions_h": len(mine) / minutes * 60,
                     "after_up_h": sum(m for _, m in mine) / minutes * 60,
                     "verdict": _verdict(sid, all_steps, info) if "tests" in info else ""})
    return rows


def recovery_rows(run: Path) -> list[dict]:
    """After each planned congestion that lowered a client's quality: is it back before that client's next planned congestion?"""
    path = run.parent / "_gen" / f"{run.name}-plan.json"
    events = [e for e in json.loads(path.read_text())["events"] if e["expect"]] if path.exists() else []
    topo, zero, rows = load_topology(run / "topology.yaml"), zero_us(run), []
    for sid in sorted({c for e in events for c in e["expect"]}):
        server = topo.subscribers[sid].connects_to
        b = boundaries(run, server, sid, zero)
        mine = sorted((e for e in events if sid in e["expect"]), key=lambda e: e["start_s"])
        for e, after in zip(mine, [*mine[1:], None]):
            old = b[b.t < e["start_s"]].new_kbps
            until = after["start_s"] if after else float(b.t.iloc[-1])
            if not len(old) or b[b.t.between(e["start_s"], e["end_s"] + 1)].new_kbps.min() >= old.iloc[-1]:
                continue                                 # not there yet, or it kept its quality
            back = b[(b.t >= e["end_s"]) & (b.new_kbps >= old.iloc[-1])].t
            wait = float(back.iloc[0]) - e["end_s"] if len(back) else float("inf")
            rows.append({"run_id": run.name, "event": e["event"], "client_id": sid, "cc": topo.publishers[server].cc_algo, "end_s": e["end_s"],
                         "before_kbps": int(old.iloc[-1]), "recovered_s": round(wait, 3) if np.isfinite(wait) else "", "next_event_s": round(until - e["end_s"], 3),
                         "in_time": int(e["end_s"] + wait <= until)})
    return rows


def _verdict(sid: str, steps: pd.DataFrame, info: dict) -> str:
    from experiments.abr import verdict
    return verdict(sid, steps, info["seed"])


def summarize(rows: list[dict]) -> list[dict]:
    """Per controller and mode: first the mean over the clients of a run, then over the repetitions, then over the scenarios"""
    d = pd.DataFrame(rows).assign(config=lambda x: x.run_id.str.replace(r"-r\d+$", "", regex=True))
    keys = ["cc", "mode"]
    m = d.groupby([*keys, "config", "run_id"])[list(MEASURES)].mean().groupby([*keys, "config"]).mean().groupby(keys).mean()
    n = d.groupby(keys).agg(runs=("run_id", "nunique"), clients=("client_id", "size"))
    return m.join(n).reset_index().to_dict("records")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("campaign", type=Path)
    a = ap.parse_args(argv)
    runs = sorted(d for d in a.campaign.iterdir() if re.search(r"-r\d+$", d.name) and run_finished(d)
                  and any(d.glob("publishers/*/*-abr.csv")))                 # older runs have no such log
    if not runs:
        print(f"no finished run with bitrate logs in {a.campaign}")
        return 1
    rows = [r for run in runs for r in client_rows(run)]
    out = a.campaign / "evaluation"
    out.mkdir(exist_ok=True)
    table = summarize(rows)
    C.write_csv(out / "abr-clients.csv", rows, CLIENT)
    C.write_csv(out / "abr.csv", table, ("cc", "mode", "runs", "clients", *MEASURES))
    print(pd.DataFrame(table)[["cc", "mode", "runs", "clients", *MEASURES]].round(3).to_string(index=False))
    back = [r for run in runs for r in recovery_rows(run)]
    C.write_csv(out / "abr-recovery.csv", back, RECOVERY)
    for cc in sorted({r["cc"] for r in back}):
        x = [r for r in back if r["cc"] == cc]
        waits = [r["recovered_s"] for r in x if r["recovered_s"] != ""]
        print(f"  {cc}: quality back before the client's next congestion {sum(r['in_time'] for r in x)} of {len(x)} times"
              + (f", after {np.median(waits):.0f} s (median)" if waits else ""))
    for r in rows:
        if r["verdict"]:
            print(f"  {r['verdict']:5s} {r['run_id']:10s} {r['client_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
