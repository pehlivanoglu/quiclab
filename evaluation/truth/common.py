"""Shared input of the paper ground truths (gt-flowbot, gt-hayes): a run's flows, their paths and the queue time
series of every sampled router egress. Read only; works on testbed runs, simulation runs and paper-baseline runs
(several publishers: each flow's path starts at its own publisher; forced paths are honoured)."""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from quiclab.config.scenario import load_scenario  # noqa: E402
from quiclab.config.schema import load_topology  # noqa: E402
from quiclab.orchestrator.mininet_backend import _path_hops  # noqa: E402
from quiclab.runtime import edge_interfaces  # noqa: E402

SHUTDOWN_S = 1.0     # last second of a run: clients close


@dataclass
class Queue:
    hop: tuple[str, str]
    source: str                   # file the samples came from
    interval_s: float             # median sample spacing
    t: np.ndarray                 # run time (s) of each sample
    q: np.ndarray                 # queue_packets (testbed netem egress: minus the packets in the delay line)
    delay_line: float = 0.0       # median packets removed as delay-line content (0: none)


@dataclass
class RunData:
    path: Path
    duration: float
    flows: dict[str, list[tuple[str, str]]]                     # flow -> forward hops, publisher to client
    presence: dict[str, tuple[float, float]]                    # flow -> (join, leave) run time
    queues: dict[tuple[str, str], Queue] = field(default_factory=dict)
    delay_ms: dict[tuple[str, str], float] = field(default_factory=dict)   # initial one-way delay per hop


def _epoch_mono_ns(run: Path) -> int:
    with (run / "events.csv").open() as f:
        e = next(csv.DictReader(f))
    if e["event"] != "epoch":
        raise ValueError(f"{run}: events.csv must start with the epoch row")
    return int(e["applied_mono_ns"]) - round(float(e["applied_s"]) * 1e9)


def load(run: Path) -> RunData:
    run = Path(run)
    topo = load_topology(run / "topology.yaml")
    scen = load_scenario(run / "scenario.yaml", topo)
    data = RunData(run, float(scen.duration_s), {}, {})
    for sid, sub in topo.subscribers.items():
        data.flows[sid] = _path_hops(topo, sub.connects_to, sid)
        joined, left = scen.presence(sid)
        data.presence[sid] = (joined, scen.duration_s if left is None else left)
    for edge, link in zip(edge_interfaces(topo), topo.links):
        fwd, rev = scen.initial_link(link.from_, link.to)
        data.delay_ms[(edge.a, edge.b)] = fwd.delay_ms or 0.0
        data.delay_ms[(edge.b, edge.a)] = rev.delay_ms or 0.0
    epoch = _epoch_mono_ns(run)
    testbed = not (run / "sim").is_dir()          # simulation runs keep the plan in sim/
    on_paths = {h for hops in data.flows.values() for h in hops}
    for edge in edge_interfaces(topo):
        for node, peer, iface in ((edge.a, edge.b, edge.a_iface), (edge.b, edge.a, edge.b_iface)):
            if (node, peer) not in on_paths:
                continue
            base = run / "router-metrics" / node
            fine, coarse = base / f"{iface}-queue.csv", base / f"{iface}.csv"
            src = fine if fine.exists() else coarse if coarse.exists() else None
            if src is None:
                continue
            t, q, backlog = [], [], []
            with src.open() as f:
                for r in csv.DictReader(f):
                    t.append((int(r["timestamp_mono_ns"]) - epoch) / 1e9)
                    q.append(float(r["queue_packets"]))
                    backlog.append(float(r["queue_backlog_bytes"]))
            t, q, b = np.asarray(t), np.asarray(q), np.asarray(backlog)
            keep = (t >= 0) & (t <= data.duration - SHUTDOWN_S)
            t, q, b = t[keep], q[keep], b[keep]
            if len(t) < 2:
                continue
            line = 0.0
            delay = data.delay_ms.get((node, peer), 0.0)
            if testbed and delay > 0 and coarse.exists():
                q, line = _minus_delay_line(t, q, b, coarse, epoch, delay)
            data.queues[(node, peer)] = Queue((node, peer), str(src.relative_to(run)),
                                              float(np.median(np.diff(t))), t, q, line)
    return data


def _minus_delay_line(t, q, backlog, coarse: Path, epoch: int, delay_ms: float):
    """Testbed (Mininet): a netem delay is a queue, so queue_packets also counts the packets that only wait out the
    propagation delay. Those are about departure rate x delay; remove them (rate: the 25 ms CSV's transmitted bytes,
    held; packet size: backlog bytes / packets). The simulation applies delay in the channel and needs no correction."""
    tt, rate = [], []
    with coarse.open() as f:
        for r in csv.DictReader(f):
            dt = int(r["interval_ns"]) / 1e9
            if dt <= 0:
                continue
            tt.append((int(r["timestamp_mono_ns"]) - epoch) / 1e9)
            rate.append(int(r["transmitted_bytes"]) / dt)
    if not tt:
        return q, 0.0
    in_line_bytes = hold(np.asarray(tt), np.asarray(rate), t) * delay_ms / 1000
    pkt = np.where(q > 0, backlog / np.maximum(q, 1), np.nan)
    size = float(np.nanmedian(pkt)) if np.any(q > 0) else 0.0
    size = size or 1250.0                                    # a nearly idle link: most samples have no bytes
    line = in_line_bytes / size
    return np.maximum(0.0, np.round(q - line)), float(np.median(line))


def hold(t: np.ndarray, x: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """Value of the last sample at or before each grid time (the first sample before the first one)."""
    i = np.searchsorted(t, grid, side="right") - 1
    return x[np.clip(i, 0, len(x) - 1)]


def hop_name(h: tuple[str, str]) -> str:
    return f"{h[0]}->{h[1]}"


def segments(grid: np.ndarray, labels: dict[str, list[str]], step: float) -> list[dict]:
    """Run-length rows (flow, start_s, end_s, label) of per-grid-point labels."""
    out = []
    for flow, lab in labels.items():
        start = 0
        for i in range(1, len(lab) + 1):
            if i == len(lab) or lab[i] != lab[start]:
                out.append({"flow": flow, "start_s": round(float(grid[start]), 4),
                            "end_s": round(float(grid[i - 1]) + step, 4), "label": lab[start]})
                start = i
    return out


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
